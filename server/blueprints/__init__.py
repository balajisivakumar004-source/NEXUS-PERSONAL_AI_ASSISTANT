"""
NEXUS Flask Blueprints Package
Phase 2, Step 2.4, Step 2.5A & Step 2.5B Controlled Architectural Extraction
"""
try:
    from server.blueprints.auth import auth_bp
    from server.blueprints.shield import shield_bp
    from server.blueprints.tasks import tasks_bp
    from server.blueprints.calendar import calendar_bp
    from server.blueprints.scheduler import scheduler_bp
    from server.blueprints.vault import vault_bp
    from server.blueprints.location import location_bp
    from server.blueprints.research import research_bp
    from server.blueprints.media import media_bp
    from server.blueprints.devices import devices_bp
    from server.blueprints.news import news_bp
    from server.blueprints.system import system_bp
    from server.blueprints.diagnostics import diagnostics_bp
    from server.blueprints.sync import sync_bp
    from server.blueprints.chat import chat_bp
except (ImportError, ModuleNotFoundError):
    from .auth import auth_bp
    from .shield import shield_bp
    from .tasks import tasks_bp
    from .calendar import calendar_bp
    from .scheduler import scheduler_bp
    from .vault import vault_bp
    from .location import location_bp
    from .research import research_bp
    from .media import media_bp
    from .devices import devices_bp
    from .news import news_bp
    from .system import system_bp
    from .diagnostics import diagnostics_bp
    from .sync import sync_bp
    from .chat import chat_bp

__all__ = [
    "auth_bp",
    "shield_bp",
    "tasks_bp",
    "calendar_bp",
    "scheduler_bp",
    "vault_bp",
    "location_bp",
    "research_bp",
    "media_bp",
    "devices_bp",
    "news_bp",
    "system_bp",
    "diagnostics_bp",
    "sync_bp",
    "chat_bp",
]
