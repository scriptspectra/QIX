# app/crud.py
from sqlmodel import Session
from sqlalchemy.dialects.postgresql import insert
from .db import engine, NewsItem, SinhalaNewsItem
from .schemas import NewsItemCreate, SinhalaNewsItemCreate

# -------------------------
# English news insertion
# -------------------------
def create_news_item(item: NewsItemCreate):
    stmt = insert(NewsItem).values(
        title=item.title,
        description=item.description,
        date=item.date,
        time=item.time,
        source=item.source,
        category=item.category,
        url=item.url,
        word_count=item.word_count,
        language=item.language,
        sentiment=item.sentiment
    ).on_conflict_do_nothing(
        index_elements=['title', 'description']  # requires UNIQUE(title, description)
    )

    try:
        stmt = stmt.returning(NewsItem)
    except Exception:
        pass

    with Session(engine) as session:
        try:
            result = session.exec(stmt)
            inserted = None
            try:
                inserted = result.one_or_none()
            except Exception:
                try:
                    inserted = result.first()
                except Exception:
                    inserted = None
            session.commit()
        except Exception:
            session.execute(stmt)
            session.commit()
            inserted = None

    if inserted is not None:
        try:
            from .stability import push_items
            item_dict = item.dict()
            try:
                push_items([item_dict])
            except Exception:
                pass
        except Exception:
            pass

    return item

# -------------------------
# Sinhala news insertion
# -------------------------
def create_sinhala_news_item(item: SinhalaNewsItemCreate):
    stmt = insert(SinhalaNewsItem).values(
        title=item.title,
        description=item.description,
        date=item.date,
        time=item.time,
        source=item.source,
        category=item.category,
        url=item.url,
        word_count=item.word_count,
        language=item.language,
        sentiment=item.sentiment
    ).on_conflict_do_nothing(
        index_elements=['title', 'description']  # requires UNIQUE(title, description)
    )

    try:
        stmt = stmt.returning(SinhalaNewsItem)
    except Exception:
        pass

    with Session(engine) as session:
        try:
            result = session.exec(stmt)
            inserted = None
            try:
                inserted = result.one_or_none()
            except Exception:
                try:
                    inserted = result.first()
                except Exception:
                    inserted = None
            session.commit()
        except Exception:
            session.execute(stmt)
            session.commit()
            inserted = None

    if inserted is not None:
        try:
            from .stability import push_items
            item_dict = item.dict()
            try:
                push_items([item_dict])
            except Exception:
                pass
        except Exception:
            pass

    return item

from .db import TamilNewsItem
from .schemas import TamilNewsItemCreate

# -------------------------
# Tamil news insertion
# -------------------------
def create_tamil_news_item(item: TamilNewsItemCreate):
    stmt = insert(TamilNewsItem).values(
        title=item.title,
        description=item.description,
        date=item.date,
        time=item.time,
        source=item.source,
        category=item.category,
        url=item.url,
        word_count=item.word_count,
        language=item.language,
        sentiment=item.sentiment,
        thumbnail_url=item.thumbnail_url,
        comments_count=item.comments_count
    ).on_conflict_do_nothing(
        index_elements=['title', 'description']  # requires UNIQUE(title, description)
    )

    try:
        stmt = stmt.returning(TamilNewsItem)
    except Exception:
        pass

    with Session(engine) as session:
        try:
            result = session.exec(stmt)
            inserted = None
            try:
                inserted = result.one_or_none()
            except Exception:
                try:
                    inserted = result.first()
                except Exception:
                    inserted = None
            session.commit()
        except Exception as e:
            print(f"❌ Error executing Tamil news insert: {e}")
            import traceback
            traceback.print_exc()
            try:
                session.execute(stmt)
                session.commit()
            except Exception as e2:
                print(f"❌ Error in fallback insert: {e2}")
                session.rollback()
            inserted = None

    if inserted is not None:
        try:
            from .stability import push_items
            item_dict = item.dict()
            try:
                push_items([item_dict])
            except Exception:
                pass
        except Exception:
            pass

    return item
