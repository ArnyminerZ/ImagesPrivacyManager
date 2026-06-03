from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base


class Member(Base):
    __tablename__ = "members"

    id = Column(Integer, primary_key=True, index=True)
    numero_socio = Column(Integer, unique=True, index=True, nullable=False)
    nombre = Column(String, nullable=False)
    nombre_normalizado = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Album(Base):
    __tablename__ = "albums"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    publish_date = Column(DateTime, nullable=True)  # null = visible immediately
    created_at = Column(DateTime, default=datetime.utcnow)

    photos = relationship("Photo", back_populates="album", foreign_keys="Photo.album_id")


class Photo(Base):
    __tablename__ = "photos"

    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String, nullable=False)
    original_filename = Column(String, nullable=False)
    image_width = Column(Integer, nullable=True)
    image_height = Column(Integer, nullable=True)
    processing_status = Column(String, default="pending")  # pending, processing, done, error
    social_media_posted = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    album = relationship("Album", back_populates="photos", foreign_keys=[album_id])
    faces = relationship("Face", back_populates="photo", cascade="all, delete-orphan")


class Face(Base):
    __tablename__ = "faces"

    id = Column(Integer, primary_key=True, index=True)
    photo_id = Column(Integer, ForeignKey("photos.id", ondelete="CASCADE"), nullable=False)
    x = Column(Integer, nullable=False)
    y = Column(Integer, nullable=False)
    width = Column(Integer, nullable=False)
    height = Column(Integer, nullable=False)
    is_censored = Column(Boolean, default=False)
    censored_by_member_id = Column(Integer, ForeignKey("members.id"), nullable=True)
    censored_at = Column(DateTime, nullable=True)

    photo = relationship("Photo", back_populates="faces")
