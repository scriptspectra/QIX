# app/schemas.py
from pydantic import BaseModel
from typing import Optional

class NewsItemCreate(BaseModel):
    title: str
    description: str
    date: str
    time: str
    source: Optional[str] = None
    category: Optional[str] = None
    url: Optional[str] = None
    word_count: Optional[int] = None
    language: Optional[str] = "en"
    sentiment: Optional[float] = None

# --- Add this for Sinhala news ---
class SinhalaNewsItemCreate(BaseModel):
    title: str
    description: str
    date: str
    time: str
    source: Optional[str] = None
    category: Optional[str] = None
    url: Optional[str] = None
    word_count: Optional[int] = None
    language: Optional[str] = "si"  # Default to Sinhala
    sentiment: Optional[float] = None

# --- Tamil news schema ---
class TamilNewsItemCreate(BaseModel):
    title: str
    description: str
    date: str
    time: str
    source: Optional[str] = None
    category: Optional[str] = None
    url: Optional[str] = None
    word_count: Optional[int] = None
    language: Optional[str] = "ta"  # Default to Tamil
    sentiment: Optional[float] = None
    thumbnail_url: Optional[str] = None
    comments_count: Optional[int] = None