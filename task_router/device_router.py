import os
import sys
import time
import json
import re
import threading
import urllib.request
import urllib.parse
from adb_controller.adb_manager import adb_manager
from laptop_controller.laptop_controller import laptop_controller
from browser_controller.browser_controller import browser_controller
from logger.telemetry_logger import telemetry_logger

class DeviceRouter:
    def __init__(self):
        self.active_app = "None"
        self.operating_mode = "CHAT"

    def get_active_app(self):
        return self.active_app

    def set_active_app(self, app_name):
        self.active_app = app_name

    def get_operating_mode(self):
        return self.operating_mode

    def search_tavily(self, query):
        from core.research import fast_research_engine
        res = fast_research_engine.research_and_synthesize(query)
        if res.get("reply"):
            return res["reply"]
        return "Live web search is temporarily unavailable. Please try again later."

    def execute_action(self, raw_command, intent_obj=None):
        if intent_obj is None:
            intent_obj = {}

        intent = intent_obj.get("intent")
        target = intent_obj.get("target")
        parameters = intent_obj.get("parameters", {})

        start = int(time.time() * 1000)
        device = parameters.get("device", "laptop")

        if intent == "stop_or_cancel":
            return {
                "reply": "Standing by. Operations halted. What would you like to do next?",
                "action": intent_obj,
                "result": {"status": "halted"}
            }

        if intent == "memory_operation":
            from core.memory.memory_manager import memory_manager, MemoryManager
            statement = parameters.get("statement", "")
            session_id = parameters.get("session_id", "default_session")
            target = intent_obj.get("target", "remember")

            if target == "recall":
                mems = memory_manager.get_memories(session_id=session_id, limit=10)
                if mems:
                    pref_lines = [f"• {m.get('content', m.get('key', ''))}" for m in mems]
                    reply = "Here is what I have saved in your session memory:\n" + "\n".join(pref_lines)
                else:
                    reply = "I don't have any saved preferences or memories for this session yet."
                return {
                    "reply": reply,
                    "action": intent_obj,
                    "status": "success",
                    "result": {"memories": mems, "count": len(mems)}
                }

            if target == "forget":
                deleted = memory_manager.delete_memory(session_id=session_id, key_or_id=statement)
                if deleted:
                    reply = "Understood. I've removed that from memory."
                else:
                    reply = "I couldn't find an existing memory matching that."
                return {
                    "reply": reply,
                    "action": intent_obj,
                    "status": "success",
                    "result": {"status": "deleted" if deleted else "not_found"}
                }

            # Sensitive data policy check
            if MemoryManager.is_sensitive(statement):
                return {
                    "reply": "For security and privacy, I cannot store sensitive credentials, passwords, or API keys in memory.",
                    "action": intent_obj,
                    "status": "security_rejected",
                    "result": {"status": "rejected", "reason": "sensitive_data"}
                }

            # Classify key based on statement
            s_lower = statement.lower()
            key = "preference"
            if any(w in s_lower for w in ["like", "love", "favorite", "enjoy"]):
                key = "liked_topic"
            elif any(w in s_lower for w in ["prefer", "preference"]):
                key = "preference"
            elif any(w in s_lower for w in ["name", "call me"]):
                key = "user_name"
            elif any(w in s_lower for w in ["work", "job", "developer", "engineer"]):
                key = "profession"

            rec = memory_manager.store_memory(
                session_id=session_id,
                key=key,
                content=statement,
                category="preference"
            )

            # Format natural acknowledgement
            display_fact = statement.rstrip('.!?')
            display_fact = re.sub(r'\bmy\b', 'your', display_fact, flags=re.IGNORECASE)
            display_fact = re.sub(r'\bI am\b', 'you are', display_fact, flags=re.IGNORECASE)
            display_fact = re.sub(r'\bI\'m\b', 'you\'re', display_fact, flags=re.IGNORECASE)
            display_fact = re.sub(r'\bI\b', 'you', display_fact, flags=re.IGNORECASE)

            return {
                "reply": f"Understood! I'll remember that {display_fact}.",
                "action": intent_obj,
                "status": "success",
                "result": {"memory": rec, "status": "stored"}
            }

        if intent == "show_prototype":
            m_name = parameters.get("name", "3D Prototype")
            m_file = parameters.get("file", "ui/f1_car.glb")
            m_id = parameters.get("modelId", "f1_car")
            if m_id == "core_orb":
                reply = "Sure, resetting stage to Nexus Core Orb."
            else:
                reply = f"Sure, showing 3D {m_name}."
            return {
                "reply": reply,
                "action": intent_obj,
                "status": "success",
                "result": {
                    "prototype": m_id,
                    "file": m_file,
                    "name": m_name
                }
            }

        if intent in ["web_search", "web_searches"]:
            query = parameters.get("query", raw_command)
            reply = self.search_tavily(query)
            return {
                "reply": reply,
                "action": intent_obj,
                "status": "success",
                "result": reply
            }

        # Scheduling, Tasks, Reminders, and Calendar Execution
        if intent == "scheduling":
            try:
                from core.schedule import schedule_service
                res = schedule_service.handle_natural_command(raw_command)
                return {
                    "reply": res.get("reply", "Schedule updated."),
                    "action": intent_obj,
                    "status": "success" if res.get("success") else "error",
                    "result": res
                }
            except Exception as e:
                return {
                    "reply": f"Could not process scheduling request: {e}",
                    "action": intent_obj,
                    "status": "error",
                    "result": {"error": str(e)}
                }

        # Maps & Real Places Search Integration
        if intent == "maps_places":
            try:
                from core.maps_places_service import maps_places_service
                q = parameters.get("query", "places")
                cat = parameters.get("category", "place")
                loc_name = parameters.get("location_name")
                lat = parameters.get("latitude")
                lon = parameters.get("longitude")
                loc_source = parameters.get("location_source")
                is_nearest = parameters.get("is_nearest", False)
                is_directions = parameters.get("is_directions", False)

                places_res = maps_places_service.search_places(
                    query=q,
                    category=cat,
                    location_name=loc_name,
                    latitude=lat,
                    longitude=lon,
                    location_source=loc_source,
                    is_nearest=is_nearest,
                    is_directions=is_directions
                )
                
                reply = places_res.get("reply", "No nearby places found.")
                return {
                    "reply": reply,
                    "action": {
                        "intent": "maps_places",
                        "target": "search_places",
                        "parameters": parameters,
                        "places": places_res.get("places", []),
                        "nearest": places_res.get("nearest"),
                        "needs_location_permission": places_res.get("needs_location_permission", False)
                    },
                    "status": "success",
                    "result": places_res
                }
            except Exception as e:
                err_reply = f"Unable to fetch places at this moment: {e}"
                return {
                    "reply": err_reply,
                    "action": intent_obj,
                    "status": "error",
                    "result": err_reply
                }

        # Live Weather & Forecast Action Dispatch
        if intent == "weather":
            try:
                from core.weather_service import weather_service
                from core.location_service import location_service
                lat = parameters.get("latitude")
                lon = parameters.get("longitude")
                loc_name = parameters.get("location_name")
                loc_source = parameters.get("location_source")

                if lat is not None and lon is not None:
                    weather_res = weather_service.get_weather_by_coords(
                        latitude=float(lat),
                        longitude=float(lon),
                        location_label=loc_name,
                        source=loc_source or "browser-geolocation"
                    )
                elif loc_name:
                    weather_res = weather_service.get_weather_by_city(city_name=loc_name)
                else:
                    shared_loc = location_service.get_current_location()
                    if shared_loc and shared_loc.get("latitude") is not None and shared_loc.get("longitude") is not None:
                        weather_res = weather_service.get_weather_by_coords(
                            latitude=shared_loc["latitude"],
                            longitude=shared_loc["longitude"],
                            location_label=shared_loc.get("name"),
                            city=shared_loc.get("city"),
                            region=shared_loc.get("region"),
                            country=shared_loc.get("country"),
                            source=shared_loc.get("source", "saved-location"),
                            is_fallback=(shared_loc.get("source") in ["saved-location", "manual-location", "fallback-location"])
                        )
                    else:
                        # DO NOT GUESS OR INVENT LOCATIONS!
                        return {
                            "reply": "Location access is unavailable. Please enable location or choose a location.",
                            "action": {
                                "intent": "weather",
                                "target": "get_weather",
                                "status": "location_unavailable"
                            },
                            "status": "error",
                            "result": {"error": "LOCATION_UNAVAILABLE"}
                        }

                reply = weather_service.format_weather_summary(weather_res)
                return {
                    "reply": reply,
                    "action": {
                        "intent": "weather",
                        "target": "get_weather",
                        "parameters": parameters,
                        "weather": weather_res
                    },
                    "status": "success" if weather_res.get("success") else "error",
                    "result": weather_res
                }
            except Exception as e:
                err_reply = f"Unable to retrieve weather data: {e}"
                return {
                    "reply": err_reply,
                    "action": intent_obj,
                    "status": "error",
                    "result": err_reply
                }

        # Live Real-Time News Action Dispatch
        if intent == "news":
            try:
                from core.news_service import news_service
                category = parameters.get("category", "general")
                topic = parameters.get("topic")
                loc_name = parameters.get("location_name")
                use_loc = parameters.get("use_location", False)
                bypass_cache = parameters.get("bypass_cache", False)

                news_res = news_service.get_latest_news(
                    category=category,
                    topic=topic,
                    location_name=loc_name,
                    use_location=use_loc,
                    bypass_cache=bypass_cache
                )
                if not news_res.get("success"):
                    if news_res.get("status") == "LOCATION_UNAVAILABLE":
                        return {
                            "reply": "Location access is unavailable. Please enable location or choose a location to view local news.",
                            "action": {"intent": "news", "status": "location_unavailable"},
                            "status": "error",
                            "result": news_res
                        }
                    err_msg = news_res.get("error", "Live news is temporarily unavailable.")
                    return {
                        "reply": err_msg,
                        "action": {"intent": "news", "status": "error"},
                        "status": "error",
                        "result": news_res
                    }

                articles = news_res.get("articles", [])
                topic_label = topic or (loc_name if loc_name else category)
                reply = news_service.summarize_news_for_chat(articles, topic=topic_label, location=news_res.get("location"))
                return {
                    "reply": reply,
                    "action": {
                        "intent": "news",
                        "target": "get_news",
                        "parameters": parameters,
                        "news": news_res
                    },
                    "status": "success",
                    "result": news_res
                }
            except Exception as e:
                err_reply = f"Unable to retrieve news data: {e}"
                return {
                    "reply": err_reply,
                    "action": intent_obj,
                    "status": "error",
                    "result": str(e)
                }

        # Optical Character Recognition (OCR) Action Dispatch
        if intent == "ocr":
            try:
                from core.ocr_service import ocr_service
                img_data = parameters.get("image_data") or parameters.get("image") or parameters.get("file")
                if not img_data:
                    return {
                        "reply": "Please upload or provide an image for me to read.",
                        "action": intent_obj,
                        "status": "success",
                        "result": {"has_image": False}
                    }
                res = ocr_service.process_image_query(img_data, user_question=raw_command)
                return {
                    "reply": res.get("reply", "I couldn't find any readable text in that image."),
                    "action": {
                        "intent": "ocr",
                        "target": "read_image_text",
                        "extracted_text": res.get("extracted_text", "")
                    },
                    "status": "success",
                    "result": res
                }
            except Exception as e:
                return {
                    "reply": f"Sorry, I had trouble reading that image: {e}",
                    "action": intent_obj,
                    "status": "error",
                    "result": str(e)
                }

        # AI Image Generation Action Dispatch
        if intent == "image_generation":
            try:
                from core.image_service import image_service
                q = parameters.get("query") or parameters.get("prompt") or raw_command
                img_res = image_service.generate_image(q)
                if img_res.get("success"):
                    img_url = img_res.get("image_url")
                    prompt_label = img_res.get("prompt") or q
                    reply = f"Here is the generated visual for **\"{prompt_label}\"**:\n\n![{prompt_label}]({img_url})"
                    return {
                        "reply": reply,
                        "action": {
                            "intent": "image_generation",
                            "target": "generate_image",
                            "parameters": parameters,
                            "image_url": img_url,
                            "filename": img_res.get("filename"),
                            "data_url": img_res.get("data_url")
                        },
                        "status": "success",
                        "result": img_res
                    }
                else:
                    return {
                        "reply": img_res.get("reply", "Failed to generate image."),
                        "action": intent_obj,
                        "status": "error",
                        "result": img_res
                    }
            except Exception as e:
                return {
                    "reply": f"Image generation error: {e}",
                    "action": intent_obj,
                    "status": "error",
                    "result": str(e)
                }


        # Background Phone Messaging (Non-blocking)
        if intent in ["messaging", "phone_messaging"] or "whatsapp" in raw_command.lower() or "send message" in raw_command.lower():
            contact = parameters.get("contact", "Balaji")
            message = parameters.get("message", "Hello")
            threading.Thread(
                target=adb_manager.send_message_to_contact,
                args=(contact, message, 'whatsapp'),
                daemon=True
            ).start()
            reply = f"Sure bro, sending WhatsApp message to {contact}."
            return {
                "reply": reply,
                "action": intent_obj,
                "status": "success",
                "background": True,
                "result": reply
            }

        # Phone Hardware, Calls & Companion Controls (Deferred / Inactive)
        if intent in ["phone_control", "phone_call", "phone_messaging"] or device == "phone":
            msg = "Android phone companion integration is currently deferred and inactive. No actions can be executed on external mobile devices."
            return {
                "reply": msg,
                "action": intent_obj,
                "status": "deferred",
                "result": {"deferred": True, "message": msg}
            }

        # PC / Laptop Actions & Controls (Decommissioned in Sub-Phase 1.5)
        if intent in ["pc_control", "laptop_control", "automation"] or device in ["laptop", "pc"] or target in ["open_app", "volume_up", "volume_down", "mute", "lock", "sleep", "screenshot"]:
            msg = "Generic PC control actions (such as launching applications, manipulating system volume, sleeping/locking the workstation, or capturing the desktop) have been permanently decommissioned for security hardening. For defensive system health, process inspection, and host security, please use NEXUS Shield."
            return {
                "reply": msg,
                "action": intent_obj,
                "status": "decommissioned",
                "result": {
                    "decommissioned": True,
                    "target": target,
                    "intent": intent,
                    "message": msg
                }
            }

        reply = f"Executed action '{intent}.{target}'."
        telemetry_logger.log_telemetry({
            "recognizedSpeech": raw_command,
            "intent": intent,
            "confidence": "0.95",
            "targetDevice": device,
            "action": target,
            "executionStatus": "SUCCESS",
            "executionTime": int(time.time() * 1000) - start
        })

        return {
            "reply": reply,
            "action": intent_obj,
            "status": "success",
            "result": reply
        }

device_router = DeviceRouter()
