import json
import os
from pathlib import Path

import duckdb
import requests


BASE_URL = os.getenv("SERVICE_URL", "http://127.0.0.1:8000")
DATA_DIR = Path(os.getenv("RECSYS_DATA_DIR", Path(__file__).resolve().parent))
K = 10


def get_recommendations(user_id):
    response = requests.get(
        f"{BASE_URL}/recommendations",
        params={"user_id": user_id, "k": K},
        timeout=30,
    )
    response.raise_for_status()
    print(f"GET /recommendations?user_id={user_id}&k={K}: HTTP {response.status_code}")
    result = response.json()
    assert result["user_id"] == user_id
    assert len(result["recommendations"]) == K
    assert len(set(result["recommendations"])) == K
    assert len(result["sources"]) == K
    return result


def show(title, result):
    print(title)
    print(json.dumps(result, ensure_ascii=False))
    print("OK", end="\n\n")


def main():
    response = requests.get(f"{BASE_URL}/health", timeout=10)
    response.raise_for_status()
    assert response.json() == {"status": "ok"}

    with duckdb.connect() as db:
        # Берём ID, которые действительно есть в итоговых рекомендациях.
        rows = db.execute(
            "SELECT user_id FROM read_parquet(?) LIMIT 2000",
            [str(DATA_DIR / "recommendations.parquet")],
        ).fetchall()
        user_ids = list(dict.fromkeys(row[0] for row in rows))

        print("1. Пользователь без персональных рекомендаций")
        cold_id = 2_000_000_000
        cold = get_recommendations(cold_id)
        popular = db.execute(
            "SELECT track_id FROM read_parquet(?) ORDER BY rank LIMIT ?",
            [str(DATA_DIR / "top_popular.parquet"), K],
        ).fetchall()
        assert cold["recommendations"] == [row[0] for row in popular]
        assert cold["sources"] == ["popular"] * K
        show("Популярные треки:", cold)

        print("2. Персональные рекомендации без онлайн-истории")
        for user_id in user_ids:
            personal = get_recommendations(user_id)
            if personal["online_history_size"] == 0 and "offline" in personal["sources"]:
                break
        else:
            raise AssertionError("Не найден пользователь без онлайн-истории")

        history = db.execute(
            "SELECT DISTINCT track_id FROM read_parquet(?) WHERE user_id = ?",
            [str(DATA_DIR / "events.parquet"), user_id],
        ).fetchall()
        listened = {row[0] for row in history}
        assert not listened.intersection(personal["recommendations"])
        assert "online" not in personal["sources"]
        show("Офлайн-рекомендации:", personal)

        # Выбираем трек из выданных рекомендаций и имитируем прослушивание.
        track_id = personal["recommendations"][0]
        similar = db.execute(
            "SELECT similar_track_id FROM read_parquet(?) WHERE track_id = ?",
            [str(DATA_DIR / "similar.parquet"), track_id],
        ).fetchall()
        similar_ids = {row[0] for row in similar}
        print("3. Персональные рекомендации с онлайн-историей")
        print("Новое прослушивание:", {"user_id": user_id, "track_id": track_id})
        response = requests.post(
            f"{BASE_URL}/events",
            json={"user_id": user_id, "track_id": track_id},
            timeout=30,
        )
        response.raise_for_status()
        print(f"POST /events: HTTP {response.status_code}")
        assert response.json() == {"status": "ok"}

        mixed = get_recommendations(user_id)
        assert mixed["online_history_size"] == 1
        assert track_id not in mixed["recommendations"]
        assert not listened.intersection(mixed["recommendations"])
        assert "online" in mixed["sources"]
        assert "offline" in mixed["sources"]
        for recommended, source in zip(mixed["recommendations"], mixed["sources"]):
            if source == "online":
                assert recommended in similar_ids
        show("Смешанные рекомендации:", mixed)

    print("Все три теста прошли")


if __name__ == "__main__":
    main()
