import os
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

import boto3
import duckdb
from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field


FILES = {
    "items.parquet": "recsys/data/items.parquet",
    "events.parquet": "recsys/data/events.parquet",
    "top_popular.parquet": "recsys/recommendations/top_popular.parquet",
    "recommendations.parquet": "recsys/recommendations/recommendations.parquet",
    "similar.parquet": "recsys/recommendations/similar.parquet",
}


def prepare_files(data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    missing = [name for name in FILES if not (data_dir / name).is_file()]
    if not missing:
        return

    bucket = os.getenv("BUCKET_NAME", "mle-20261112-dbe7b5c76f33")
    s3 = boto3.client(
        "s3",
        endpoint_url="https://storage.yandexcloud.net",
        region_name="ru-central1",
    )
    for name in missing:
        path = data_dir / name
        temporary = path.with_suffix(".parquet.part")
        s3.download_file(bucket, FILES[name], str(temporary))
        temporary.replace(path)


class RecommendationService:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.online_history = defaultdict(list)
        self.lock = Lock()
        with duckdb.connect() as db:
            rows = db.execute(
                "SELECT track_id FROM read_parquet(?) ORDER BY rank",
                [self.path("top_popular.parquet")],
            ).fetchall()
        self.popular = [row[0] for row in rows]

    def path(self, file):
        return str(self.data_dir / file)

    def add_event(self, user_id, track_id):
        with duckdb.connect() as db:
            exists = db.execute(
                "SELECT track_id FROM read_parquet(?) WHERE track_id = ? LIMIT 1",
                [self.path("items.parquet"), track_id],
            ).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Трек не найден")

        with self.lock:
            self.online_history[user_id].append(track_id)

    def recommend(self, user_id, k):
        with self.lock:
            online_history = list(self.online_history.get(user_id, []))

        with duckdb.connect() as db:
            history = db.execute(
                "SELECT DISTINCT track_id FROM read_parquet(?) WHERE user_id = ?",
                [self.path("events.parquet"), user_id],
            ).fetchall()
            offline = db.execute(
                "SELECT track_id FROM read_parquet(?) WHERE user_id = ? ORDER BY rank",
                [self.path("recommendations.parquet"), user_id],
            ).fetchall()

            # Похожие треки для трёх последних онлайн-событий.
            online = []
            recent_tracks = list(dict.fromkeys(reversed(online_history)))[:3]
            for track_id in recent_tracks:
                rows = db.execute(
                    "SELECT similar_track_id FROM read_parquet(?) "
                    "WHERE track_id = ? ORDER BY rank",
                    [self.path("similar.parquet"), track_id],
                ).fetchall()
                online.extend(row[0] for row in rows)

            excluded = {row[0] for row in history}
            excluded.update(online_history)
            recommendations = []
            sources = []

            def add_one(candidates, source):
                for track_id in candidates:
                    if track_id not in excluded:
                        recommendations.append(track_id)
                        sources.append(source)
                        excluded.add(track_id)
                        return True
                return False

            # По очереди берём онлайн- и офлайн-рекомендации.
            online_iter = iter(online)
            offline_iter = iter(row[0] for row in offline)
            while len(recommendations) < k:
                added_online = add_one(online_iter, "online")
                added_offline = False
                if len(recommendations) < k:
                    added_offline = add_one(offline_iter, "offline")
                if not added_online and not added_offline:
                    break

            # Если персональных вариантов мало, добавляем популярные треки.
            popular_iter = iter(self.popular)
            while len(recommendations) < k and add_one(popular_iter, "popular"):
                pass

            # Для очень активных пользователей список популярных может закончиться.
            if len(recommendations) < k:
                rows = db.execute(
                    "SELECT track_id FROM read_parquet(?) "
                    "WHERE track_id NOT IN (SELECT unnest(?::INTEGER[])) "
                    "ORDER BY track_id LIMIT ?",
                    [self.path("items.parquet"), list(excluded), k - len(recommendations)],
                ).fetchall()
                for row in rows:
                    recommendations.append(row[0])
                    sources.append("catalog")

        return {
            "user_id": user_id,
            "recommendations": recommendations,
            "sources": sources,
            "online_history_size": len(online_history),
        }


class Event(BaseModel):
    user_id: int = Field(ge=0, le=2147483647)
    track_id: int = Field(gt=0, le=2147483647)


@asynccontextmanager
async def lifespan(app):
    data_dir = Path(os.getenv("RECSYS_DATA_DIR", Path(__file__).resolve().parent))
    prepare_files(data_dir)
    app.state.service = RecommendationService(data_dir)
    yield


app = FastAPI(title="Рекомендации музыкальных треков", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/events")
def add_event(event: Event, request: Request):
    request.app.state.service.add_event(event.user_id, event.track_id)
    return {"status": "ok"}


@app.get("/recommendations")
def recommendations(
    request: Request,
    user_id: int = Query(ge=0, le=2147483647),
    k: int = Query(default=10, ge=1, le=20),
):
    return request.app.state.service.recommend(user_id, k)
