from sqlalchemy import (
    Column, DateTime, Enum as SAEnum,
    ForeignKey, Integer, String, Text
)
from sqlalchemy.orm import declarative_base
import enum

Base = declarative_base()

class UserRole(str, enum.Enum):
    manager = "manager"
    employee = "employee"

class TaskStatus(str, enum.Enum):
    pending = "pending"
    in_progress = "in_progress"
    done = "done"
    overdue = "overdue"
    obstacle_found = "obstacle_found"

class TaskPriority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    login = Column(String(255), unique=True, nullable=False)
    email = Column(String(255), unique=True, nullable=True)
    tg_username = Column(String, unique=True, nullable=False) # Telegram username
    first_name = Column(String(255), nullable=False)
    last_name = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(SAEnum(UserRole), nullable=False) # роль в системе
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    role_description = Column(String, nullable=True, default="Сотрудник") # роль в команде. "Логист"

# Алиасы для чата. "Саша", "Алекс", "логист"
class UserAlias(Base):
    __tablename__ = "user_aliases"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    alias = Column(String, nullable=False)

class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True)
    name = Column(String(255), unique=True, nullable=False)

class Team(Base):
    __tablename__ = "teams"
    id = Column(Integer, primary_key=True)
    name = Column(String(255), unique=True, nullable=False)

class Task(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False) # краткое название задания
    description = Column(String, nullable=True) # описание задания
    employee_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    deadline = Column(DateTime(timezone=True), nullable=True)
    status = Column(SAEnum(TaskStatus), default=TaskStatus.pending, nullable=False)
    status_description = Column(String, nullable=True) # например "Жду ответа заказчика" при status=obstacle_found
    priority = Column(SAEnum(TaskPriority), default=TaskPriority.low, nullable=False)

