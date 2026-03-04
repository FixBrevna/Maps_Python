from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from datetime import datetime, timezone, timedelta
from math import radians, cos, sin, asin, sqrt
import traceback
import asyncio

from database import AsyncSessionLocal, Player, init_db

app = FastAPI(title="Player Tracker API")

MAX_JUMP_DISTANCE_KM = 5.0
INACTIVE_TIMEOUT_SEC = 60

def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a))
    return R * c

async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session

async def cleanup_old_players():
    while True:
        try:
            async with AsyncSessionLocal() as db:
                cutoff = datetime.now(timezone.utc) - timedelta(seconds=INACTIVE_TIMEOUT_SEC)
                stmt = delete(Player).where(Player.updated_at < cutoff)
                result = await db.execute(stmt)
                await db.commit()
                if result.rowcount > 0:
                    print(f"🧹 Удалено {result.rowcount} неактивных игроков (старше {INACTIVE_TIMEOUT_SEC} секунд)")
        except Exception as e:
            print(f"Ошибка в cleanup: {e}")
        await asyncio.sleep(60)

@app.on_event("startup")
async def startup():
    print("Старт приложения: создаём таблицы БД...")
    await init_db()
    print("Таблицы созданы (или уже существовали).")
    asyncio.create_task(cleanup_old_players())

@app.post("/location")
async def update_location(
    player_id: str = Query(...),
    lat: float = Query(...),
    lon: float = Query(...),
    color: str = Query('blue'),  # принимаем цвет
    db: AsyncSession = Depends(get_db)
):
    try:
        print(f"POST /location: player_id={player_id}, lat={lat}, lon={lon}, color={color}")
        result = await db.execute(select(Player).where(Player.player_id == player_id))
        player = result.scalar_one_or_none()

        if player:
            dist = haversine(player.lat, player.lon, lat, lon)
            print(f"Игрок существует, предыдущие координаты: {player.lat}, {player.lon}, расстояние={dist} км")
            if dist > MAX_JUMP_DISTANCE_KM:
                raise HTTPException(
                    status_code=400,
                    detail=f"Teleportation detected! Distance {dist:.2f} km > {MAX_JUMP_DISTANCE_KM} km"
                )
            player.lat = lat
            player.lon = lon
            player.color = color  # обновляем цвет
            player.updated_at = datetime.now(timezone.utc)
        else:
            print("Игрок новый, создаём запись")
            player = Player(
                player_id=player_id,
                lat=lat,
                lon=lon,
                color=color,
                updated_at=datetime.now(timezone.utc)
            )
            db.add(player)

        await db.commit()
        print("Успешно сохранено")
        return {"status": "ok", "player_id": player_id, "lat": lat, "lon": lon, "color": color}
    except HTTPException:
        raise
    except Exception as e:
        print("🔥 Необработанная ошибка в POST /location:")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

@app.get("/nearby")
async def get_nearby(
    lat: float = Query(...),
    lon: float = Query(...),
    player_id: str = Query(...),
    radius_km: float = Query(1.0),
    db: AsyncSession = Depends(get_db)
):
    try:
        print(f"GET /nearby: player_id={player_id}, lat={lat}, lon={lon}, radius={radius_km}")
        result = await db.execute(select(Player).where(Player.player_id == player_id))
        player = result.scalar_one_or_none()
        if not player:
            raise HTTPException(status_code=404, detail="Player not found. Please POST your location first.")

        dist_from_last = haversine(player.lat, player.lon, lat, lon)
        print(f"Последняя известная позиция игрока: {player.lat}, {player.lon}, расстояние от запроса={dist_from_last} км")
        if dist_from_last > MAX_JUMP_DISTANCE_KM:
            raise HTTPException(
                status_code=400,
                detail=f"Your query location is too far from your last known position ({dist_from_last:.2f} km)."
            )

        active_since = datetime.now(timezone.utc) - timedelta(seconds=INACTIVE_TIMEOUT_SEC)
        result = await db.execute(
            select(Player).where(
                Player.player_id != player_id,
                Player.updated_at >= active_since
            )
        )
        all_active = result.scalars().all()
        print(f"Найдено активных игроков (кроме себя): {len(all_active)}")

        nearby = []
        for p in all_active:
            d = haversine(lat, lon, p.lat, p.lon)
            if d <= radius_km:
                nearby.append({
                    "player_id": p.player_id,
                    "lat": p.lat,
                    "lon": p.lon,
                    "color": p.color,  # возвращаем цвет
                    "distance_km": round(d, 3),
                    "last_update": p.updated_at.isoformat()
                })

        return {
            "player_id": player_id,
            "lat": lat,
            "lon": lon,
            "radius_km": radius_km,
            "nearby_players": nearby
        }
    except HTTPException:
        raise
    except Exception as e:
        print("🔥 Необработанная ошибка в GET /nearby:")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

@app.delete("/location/{player_id}")
async def delete_player(player_id: str, db: AsyncSession = Depends(get_db)):
    try:
        result = await db.execute(select(Player).where(Player.player_id == player_id))
        player = result.scalar_one_or_none()
        if not player:
            raise HTTPException(status_code=404, detail="Player not found")
        await db.delete(player)
        await db.commit()
        return {"status": "deleted", "player_id": player_id}
    except HTTPException:
        raise
    except Exception as e:
        print("🔥 Ошибка в DELETE:")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/debug/players")
async def debug_players(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Player))
    players = result.scalars().all()
    return [
        {
            "player_id": p.player_id,
            "lat": p.lat,
            "lon": p.lon,
            "color": p.color,
            "updated_at": p.updated_at.isoformat()
        } for p in players
    ]

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
async def serve_frontend():
    return FileResponse("static/index.html")