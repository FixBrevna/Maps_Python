import asyncio
import asyncpg

async def test():
    try:
        conn = await asyncpg.connect(
            user='postgres',
            password='mysecretpassword',
            database='player_tracker',
            host='localhost',
            port=5432
        )
        print("✅ Подключение к PostgreSQL успешно!")
        await conn.close()
    except Exception as e:
        print("❌ Ошибка подключения:", e)

asyncio.run(test())