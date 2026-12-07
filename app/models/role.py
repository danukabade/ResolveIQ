from enum import Enum


class UserRole(str, Enum):
    EMPLOYEE = "employee"
    SUPPORT_AGENT = "support_agent"
    ADMIN = "admin"
