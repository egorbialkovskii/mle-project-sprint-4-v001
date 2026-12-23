# Рекомендации музыкальных треков

Проект рассчитывает популярные, персональные и похожие музыкальные треки. Первая часть выполнена в `recommendations.ipynb`.

## Подготовка

```bash
git clone https://github.com/egorbialkovskii/mle-project-sprint-4-v001.git
cd mle-project-sprint-4-v001
python3 -m venv ../env_sprint4
source ../env_sprint4/bin/activate
pip install -r requirements.txt
wget https://storage.yandexcloud.net/mle-data/ym/tracks.parquet
wget https://storage.yandexcloud.net/mle-data/ym/catalog_names.parquet
wget https://storage.yandexcloud.net/mle-data/ym/interactions.parquet
```

Укажите ключи S3 в переменных окружения `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, имя бакета — в `BUCKET_NAME`.

```bash
jupyter lab --ip=0.0.0.0 --no-browser
```

Откройте `recommendations.ipynb` и выполните ячейки сверху вниз. События читаются порциями, так как их очень много.

## Результаты первой части

В S3 по пути `recsys/data/` сохраняются `items.parquet` и `events.parquet`.

В `recsys/recommendations/` сохраняются:

- `top_popular.parquet` — популярные треки;
- `personal_als.parquet` — персональные рекомендации ALS;
- `similar.parquet` — похожие треки;
- `recommendations.parquet` — рекомендации после ранжирования.

Метрики качества рассчитаны в конце ноутбука на тестовой выборке.
