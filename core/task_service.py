import os
import json
import time
import uuid
import threading
from datetime import datetime, date
from typing import Dict, Any, List, Optional
from core.config.test_isolation import is_test_mode, resolve_path_for_mode

TASKS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "tasks.json")

class TaskService:
    """
    NEXUS Task Management & Persistence Service.
    Thread-safe persistent task storage.
    """

    def __init__(self, filepath: Optional[str] = None):
        if filepath is None or (filepath == TASKS_FILE and is_test_mode()):
            self.filepath = str(
                resolve_path_for_mode(
                    TASKS_FILE,
                    "tasks.json",
                    "NEXUS_TASKS_FILE",
                    auxiliary_suffixes=(".tmp",),
                )
            )
        else:
            self.filepath = filepath
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
        if not os.path.exists(self.filepath):
            self._save_raw([])

    def _load_raw(self) -> List[Dict[str, Any]]:
        try:
            if not os.path.exists(self.filepath):
                return []
            with open(self.filepath, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    return []
                return json.loads(content)
        except Exception as e:
            print(f"[NEXUS TaskService] Load error: {e}")
            return []

    def _save_raw(self, tasks: List[Dict[str, Any]]):
        try:
            temp_path = self.filepath + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(tasks, f, indent=2, ensure_ascii=False)
            if os.path.exists(self.filepath):
                os.replace(temp_path, self.filepath)
            else:
                os.rename(temp_path, self.filepath)
        except Exception as e:
            print(f"[NEXUS TaskService] Save error: {e}")

    def get_tasks(self, filter_type: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            tasks = self._load_raw()

        today_str = date.today().isoformat()
        
        pending_count = sum(1 for t in tasks if not t.get("completed", False))
        completed_count = sum(1 for t in tasks if t.get("completed", False))
        
        # Today tasks: due today or created today
        today_tasks_count = sum(
            1 for t in tasks
            if not t.get("completed", False) and (
                t.get("dueDate") == today_str or (not t.get("dueDate") and t.get("createdAt", "").startswith(today_str))
            )
        )

        filtered = tasks
        if filter_type:
            ft = filter_type.lower().strip()
            if ft == "pending":
                filtered = [t for t in tasks if not t.get("completed", False)]
            elif ft == "completed":
                filtered = [t for t in tasks if t.get("completed", False)]
            elif ft == "today":
                filtered = [
                    t for t in tasks
                    if t.get("dueDate") == today_str or (not t.get("dueDate") and t.get("createdAt", "").startswith(today_str))
                ]

        return {
            "success": True,
            "tasks": filtered,
            "total_count": len(tasks),
            "pending_count": pending_count,
            "completed_count": completed_count,
            "today_count": today_tasks_count,
            "today_date": today_str
        }

    def create_task(self, title: str, due_date: Optional[str] = None, priority: str = "Medium") -> Dict[str, Any]:
        clean_title = (title or "").strip()
        if not clean_title:
            return {"success": False, "error": "Task title cannot be empty."}

        clean_priority = priority.capitalize() if priority and priority.capitalize() in ["Low", "Medium", "High"] else "Medium"
        clean_due_date = due_date.strip() if due_date and due_date.strip() else ""

        now_iso = datetime.now().isoformat()
        task_id = f"task_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

        new_task = {
            "id": task_id,
            "title": clean_title,
            "completed": False,
            "priority": clean_priority,
            "dueDate": clean_due_date,
            "createdAt": now_iso,
            "updatedAt": now_iso
        }

        with self._lock:
            tasks = self._load_raw()
            # Prevent immediate duplicate spam within 2 seconds with exact same title
            if tasks and tasks[0].get("title") == clean_title and (time.time() * 1000 - int(tasks[0]["id"].split("_")[1])) < 2000:
                return {"success": True, "task": tasks[0], "message": "Task already created."}
            
            tasks.insert(0, new_task)
            self._save_raw(tasks)

        print(f"[NEXUS TaskService] Created task: id={task_id} title='{clean_title}' priority={clean_priority} due={clean_due_date}")
        return {
            "success": True,
            "task": new_task,
            "message": "Task created successfully."
        }

    def update_task(self, task_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        if not task_id:
            return {"success": False, "error": "Missing task ID."}

        with self._lock:
            tasks = self._load_raw()
            found = False
            updated_task = None

            for t in tasks:
                if t.get("id") == task_id:
                    found = True
                    if "title" in data:
                        t_title = str(data["title"]).strip()
                        if not t_title:
                            return {"success": False, "error": "Task title cannot be empty."}
                        t["title"] = t_title

                    if "priority" in data:
                        p = str(data["priority"]).capitalize()
                        if p in ["Low", "Medium", "High"]:
                            t["priority"] = p

                    if "dueDate" in data or "due_date" in data:
                        d = str(data.get("dueDate", data.get("due_date", ""))).strip()
                        t["dueDate"] = d

                    if "completed" in data:
                        t["completed"] = bool(data["completed"])

                    t["updatedAt"] = datetime.now().isoformat()
                    updated_task = t
                    break

            if not found:
                return {"success": False, "error": f"Task '{task_id}' not found."}

            self._save_raw(tasks)

        print(f"[NEXUS TaskService] Updated task: id={task_id}")
        return {
            "success": True,
            "task": updated_task,
            "message": "Task updated successfully."
        }

    def toggle_task(self, task_id: str) -> Dict[str, Any]:
        if not task_id:
            return {"success": False, "error": "Missing task ID."}

        with self._lock:
            tasks = self._load_raw()
            found = False
            updated_task = None

            for t in tasks:
                if t.get("id") == task_id:
                    found = True
                    t["completed"] = not t.get("completed", False)
                    t["updatedAt"] = datetime.now().isoformat()
                    updated_task = t
                    break

            if not found:
                return {"success": False, "error": f"Task '{task_id}' not found."}

            self._save_raw(tasks)

        status_str = "completed" if updated_task.get("completed") else "pending"
        print(f"[NEXUS TaskService] Toggled task: id={task_id} -> {status_str}")
        return {
            "success": True,
            "task": updated_task,
            "message": f"Task marked as {status_str}."
        }

    def delete_task(self, task_id: str) -> Dict[str, Any]:
        if not task_id:
            return {"success": False, "error": "Missing task ID."}

        with self._lock:
            tasks = self._load_raw()
            init_len = len(tasks)
            tasks = [t for t in tasks if t.get("id") != task_id]
            if len(tasks) == init_len:
                return {"success": False, "error": f"Task '{task_id}' not found."}

            self._save_raw(tasks)

        print(f"[NEXUS TaskService] Deleted task: id={task_id}")
        return {
            "success": True,
            "message": "Task deleted successfully."
        }


# Singleton instance
task_service = TaskService()
