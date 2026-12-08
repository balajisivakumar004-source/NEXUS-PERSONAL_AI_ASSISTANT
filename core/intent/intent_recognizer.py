import re
from core.logger.logger import logger

class IntentRecognizer:
    def recognize(self, message, history=None, workspace=None):
        if history is None:
            history = []
        logger.info('INTENT', f'Parsing intent for message: "{message}" (workspace: {workspace})')
        return self.recognize_with_fallback(message, history, workspace=workspace)

    def recognize_with_fallback(self, message, history=None, workspace=None):
        lower = message.lower()
        reasoning = "Determined via local keyword heuristic."
        intent = "general_conversation"
        target = None
        parameters = {}

        # Operational Stop / Cancel Intent (System halt / standby command)
        stop_patterns = [
            r'^(?:stop(?:\s+it)?|cancel|halt|abort|stand\s+down|stop\s+talking|stop\s+listening|shut\s+up|be\s+quiet|pause(?:\s+operations?)?|terminate|cease)[\s!\.]*$'
        ]
        if any(re.search(pat, lower.strip()) for pat in stop_patterns):
            return {
                "reasoning": "Detected operational stop / cancel command.",
                "intent": "stop_or_cancel",
                "target": "system_halt",
                "parameters": {"command": lower.strip()}
            }

        # Explicit Memory Storage / Recall / Forget Intents
        recall_match = re.search(
            r'^(?:please\s+)?(?:what\s+(?:do\s+you\s+remember|are\s+my\s+memories|preferences)|show\s+(?:my\s+)?memories|list\s+(?:my\s+)?preferences)(?:\s+about\s+me)?[\s?!.]*$',
            lower.strip(),
            re.IGNORECASE
        )
        if recall_match:
            return {
                "reasoning": "Detected explicit user memory recall request.",
                "intent": "memory_operation",
                "target": "recall",
                "parameters": {"statement": lower.strip(), "raw_message": message}
            }

        remember_match = re.search(
            r'^(?:please\s+)?(?:remember(?:\s+that)?|note\s+that|keep\s+in\s+mind(?:\s+that)?|save(?:\s+to\s+memory)?|don\'?t\s+forget(?:\s+that)?)\s+(.+)$',
            lower.strip(),
            re.IGNORECASE
        )
        if remember_match:
            statement = remember_match.group(1).strip()
            return {
                "reasoning": "Detected explicit user memory storage request.",
                "intent": "memory_operation",
                "target": "remember",
                "parameters": {"statement": statement, "raw_message": message}
            }

        forget_match = re.search(
            r'^(?:please\s+)?(?:forget(?:\s+that)?|delete\s+memory(?:\s+of)?|remove\s+preference(?:\s+for)?)\s+(.+)$',
            lower.strip(),
            re.IGNORECASE
        )
        if forget_match:
            statement = forget_match.group(1).strip()
            return {
                "reasoning": "Detected explicit user memory forget request.",
                "intent": "memory_operation",
                "target": "forget",
                "parameters": {"statement": statement, "raw_message": message}
            }

        phone_keywords = ["on my phone", "on phone", "android", "mobile", "smartphone", "in my phone"]
        laptop_keywords = ["on my laptop", "on laptop", "computer", "pc", "on pc"]

        if any(kw in lower for kw in phone_keywords):
            parameters["device"] = "phone"
        elif any(kw in lower for kw in laptop_keywords):
            parameters["device"] = "laptop"

        # 3D Prototype Hologram Commands
        prototype_map = {
            "f1": ("f1_car", "ui/f1_car.glb", "F1 Race Car"),
            "f1 car": ("f1_car", "ui/f1_car.glb", "F1 Race Car"),
            "formula 1": ("f1_car", "ui/f1_car.glb", "F1 Race Car"),
            "bmw": ("bmw", "ui/bmw.glb", "BMW Sports Car"),
            "cyber truck": ("cyber_truck", "ui/cyber_truck.glb", "Tesla Cybertruck"),
            "cybertruck": ("cyber_truck", "ui/cyber_truck.glb", "Tesla Cybertruck"),
            "truck": ("cyber_truck", "ui/cyber_truck.glb", "Tesla Cybertruck"),
            "iron man": ("iron_man", "ui/iron_man.glb", "Iron Man Armor"),
            "ironman": ("iron_man", "ui/iron_man.glb", "Iron Man Armor"),
            "rocket": ("rocket", "ui/rocket.glb", "Space Rocket"),
            "spaceship": ("rocket", "ui/rocket.glb", "Space Rocket"),
            "solar system": ("solar_system", "ui/solar_system.glb", "Solar System"),
            "planets": ("solar_system", "ui/solar_system.glb", "Solar System"),
            "space station": ("space_station", "ui/space_station.glb", "Space Station"),
            "airplane": ("airplane", "ui/airplane.glb", "Jet Airplane"),
            "plane": ("airplane", "ui/airplane.glb", "Jet Airplane"),
            "drone": ("drone", "ui/drone.glb", "Autonomous Drone"),
            "shoe": ("f1_car", "ui/f1_car.glb", "F1 Race Car (Default Prototype)"),
            "sneaker": ("f1_car", "ui/f1_car.glb", "F1 Race Car (Default Prototype)"),
            "orb": ("core_orb", "none", "Nexus Core Orb"),
            "sphere": ("core_orb", "none", "Nexus Core Orb"),
            "reset": ("core_orb", "none", "Nexus Core Orb")
        }

        if any(w in lower for w in ["show", "display", "load", "view", "prototype", "3d model", "render"]):
            for key, (m_id, m_file, m_name) in prototype_map.items():
                if key in lower:
                    return {
                        "reasoning": f"Detected 3D prototype display request for {m_name}.",
                        "intent": "show_prototype",
                        "target": "render_3d",
                        "parameters": {
                            "modelId": m_id,
                            "file": m_file,
                            "name": m_name
                        }
                    }

        # Phone Messaging
        msg_match = re.search(r'(?:send\s+(?:a\s+)?message\s+to|message|whatsapp|text)\s+([a-zA-Z0-9_\-]+)(?:\s+(?:saying|that|with)\s+(.*))?', message, re.I)
        if msg_match:
            contact = msg_match.group(1).strip()
            body_text = (msg_match.group(2) or "Hello").strip()
            return {
                "reasoning": f"Detected messaging intent for contact: {contact}",
                "intent": "phone_messaging",
                "target": "send_whatsapp",
                "parameters": {
                    "device": "phone",
                    "contact": contact,
                    "message": body_text
                }
            }

        # Phone Hardware & Volume Controls
        if "phone volume" in lower or ("volume" in lower and "phone" in lower):
            action_type = "increase" if "increase" in lower or "up" in lower else "decrease"
            return {
                "reasoning": f"Detected phone volume control ({action_type}).",
                "intent": "phone_control",
                "target": f"volume_{action_type}",
                "parameters": {"device": "phone", "action": action_type}
            }

        if "screenshot" in lower and "phone" in lower:
            return {
                "reasoning": "Detected phone screenshot request.",
                "intent": "phone_control",
                "target": "screenshot",
                "parameters": {"device": "phone"}
            }

        if "home" in lower and ("phone" in lower or "key" in lower):
            return {
                "reasoning": "Detected phone home key request.",
                "intent": "phone_control",
                "target": "home_key",
                "parameters": {"device": "phone"}
            }

        # PC / Workstation Hardware & OS Controls (Decommissioned generic PC control)
        if any(kw in lower for kw in ["volume up", "turn up volume", "increase volume", "volume down", "turn down volume", "decrease volume", "mute volume", "mute pc", "unmute"]):
            act = "volume_up" if any(k in lower for k in ["up", "increase"]) else ("mute" if "mute" in lower else "volume_down")
            return {
                "reasoning": f"Detected PC volume control ({act}).",
                "intent": "pc_control",
                "target": act,
                "parameters": {"device": "laptop", "action": act}
            }

        if any(kw in lower for kw in ["take screenshot", "take a screenshot", "capture screen", "capture desktop", "screenshot pc"]):
            return {
                "reasoning": "Detected desktop screenshot request.",
                "intent": "pc_control",
                "target": "screenshot",
                "parameters": {"device": "laptop"}
            }

        if any(kw in lower for kw in ["lock pc", "lock computer", "lock screen", "lock workstation", "lock my pc", "lock my computer"]):
            return {
                "reasoning": "Detected workstation lock request.",
                "intent": "pc_control",
                "target": "lock",
                "parameters": {"device": "laptop"}
            }

        if any(kw in lower for kw in ["sleep pc", "sleep computer", "put pc to sleep", "sleep workstation"]):
            return {
                "reasoning": "Detected workstation sleep request.",
                "intent": "pc_control",
                "target": "sleep",
                "parameters": {"device": "laptop"}
            }

        # Phone Calls
        if lower.startswith("call ") or lower.startswith("dial ") or "call on phone" in lower:
            call_match = re.search(r'(?:call|phone|dial)\s+(?:the\s+|my\s+)?([a-zA-Z0-9_\-\s]+)', message, re.I)
            contact_name = call_match.group(1).strip() if call_match else ""
            return {
                "reasoning": f"Detected phone call request for {contact_name}.",
                "intent": "phone_call",
                "target": "place_call",
                "parameters": {
                    "device": "phone",
                    "contact_name": contact_name
                }
            }

        # Normalize grammar variations (e.g. "in near me" -> "near me", "in nearby" -> "nearby")
        norm_message = re.sub(r'\bin\s+near\s+me\b', 'near me', message, flags=re.I)
        norm_message = re.sub(r'\bin\s+nearby\b', 'nearby', norm_message, flags=re.I)
        norm_message = re.sub(r'\bat\s+near\s+me\b', 'near me', norm_message, flags=re.I)
        lower = norm_message.lower()

        # Scheduling, Tasks, Reminders, and Calendar Intent
        try:
            from core.schedule.intent_classifier import ScheduleIntentClassifier, ScheduleIntent
            sched_res = ScheduleIntentClassifier.classify(norm_message)
            if sched_res.intent != ScheduleIntent.UNKNOWN:
                return {
                    "reasoning": f"Detected scheduling intent: {sched_res.intent.value} ({sched_res.item_type})",
                    "intent": "scheduling",
                    "target": "schedule_service",
                    "parameters": {
                        "schedule_intent": sched_res.intent.value,
                        "item_type": sched_res.item_type,
                        "title": sched_res.title,
                        "raw_text": message
                    }
                }
        except Exception as e:
            logger.error("INTENT", f"Error checking scheduling intent: {e}")

        # Weather & Live Meteorological Forecast Intent (Context-aware & direct - runs before Maps)
        weather_patterns = [
            r'\b(?:what(?:\'?s|\s+is)?\s+(?:the\s+)?(?:current\s+)?weather|how(?:\'?s|\s+is)?\s+(?:the\s+)?weather|weather\s+forecast|weather\s+today|weather\s+report|weather\s+update|weather\s+near\s+me|weather\s+in\s+my\s+location|weather\s+here)\b',
            r'\b(?:what(?:\'?s|\s+is)?\s+(?:the\s+)?(?:current\s+)?temperature|temperature\s+today|current\s+temperature|temperature\s+here|temperature\s+near\s+me|temperature\s+in\s+my\s+location)\b',
            r'\b(?:is\s+it\s+raining|will\s+it\s+rain|is\s+it\s+going\s+to\s+rain|rain\s+today|rain\s+here|raining\s+here|rain\s+forecast)\b',
            r'^(?:weather|forecast|temperature|current weather|live weather|in my location|my location|weather in my location|weather near me|weather here|weather today|weather report)$',
            r'\b(?:weather|forecast|temperature|rain)\s+(?:in|at|for|near)\s+([a-zA-Z\s]+)'
        ]
        
        # Check if conversation history was discussing weather for follow-ups (e.g. "in my location", "here", "my location")
        is_weather_followup = False
        location_only_patterns = [
            r'^(?:in\s+)?my\s+location$',
            r'^(?:in\s+)?(?:our\s+)?(?:my\s+)?(?:current\s+)?(?:location|area|city|town|place)$',
            r'^(?:and\s+)?(?:what\s+about\s+)?(?:in\s+)?(?:here|my\s+location|current\s+location)$',
            r'^(?:here|near\s+me|nearby)$'
        ]
        is_loc_only = any(re.search(pat, lower.strip()) for pat in location_only_patterns)
        
        if is_loc_only:
            if history:
                for h in reversed(history[-4:]):
                    h_text = (h.get("content") or "").lower()
                    if any(w in h_text for w in ["weather", "temperature", "forecast", "rain", "climate", "precipitation", "cloud", "sunny", "celsius", "°c"]):
                        is_weather_followup = True
                        break
            else:
                # Standalone "in my location" defaults to weather for current location
                is_weather_followup = True

        is_weather = is_weather_followup or any(re.search(pat, lower) for pat in weather_patterns)
        if is_weather:
            loc_match = re.search(r'\b(?:in|at|for|near)\s+([a-zA-Z\s]+?)(?:\s+(?:today|now|tomorrow|city|area|town))?$', norm_message.strip(), re.I)
            weather_loc = loc_match.group(1).strip() if loc_match else None
            ignore_locs = {'me', 'here', 'my location', 'current location', 'us', 'my area', 'town', 'my city', 'my place', 'nearby', 'near me', 'by', 'near by', 'close by', 'around here', 'around us', 'this location', 'our location', 'our area'}
            if weather_loc and weather_loc.lower() in ignore_locs:
                weather_loc = None
            return {
                "reasoning": f"Detected Live Weather Forecast intent (Location: {weather_loc or 'device_geolocation'}, Contextual: {is_weather_followup}).",
                "intent": "weather",
                "target": "get_weather",
                "parameters": {
                    "location_name": weather_loc
                }
            }

        # Live News & Breaking Headlines Intent Detection (Runs before Maps & generic Web Search)
        news_patterns = [
            r'\b(?:what(?:\'?s|\s+is)?\s+(?:the\s+)?(?:latest|current|breaking|today\'?s?)\s+news|latest\s+news|breaking\s+news|current\s+news|today\'?s?\s+news|news\s+today|news\s+headlines?|top\s+news|top\s+headlines?)\b',
            r'\b(?:latest|recent|today\'?s?)\s+([a-zA-Z\s]+?)\s+news(?:\s+today|\s+now)?\b',
            r'\bnews\s+(?:about|on|regarding|in|for|near)\s+([a-zA-Z\s]+)',
            r'^(?:news|latest news|breaking news|today\'s news|tech news|ai news|tamil nadu news|india news|world news|local news)$'
        ]

        if any(re.search(pat, lower) for pat in news_patterns):
            is_local = any(kw in lower for kw in ["near me", "nearby", "in my location", "my location", "local", "here"])
            category = "general"
            topic = None
            loc_name = None

            if is_local:
                category = "local"
            elif "tamil nadu" in lower or "tamilnadu" in lower:
                category = "tamil nadu"
            elif "ai" in lower or "artificial intelligence" in lower:
                category = "ai"
            elif "tech" in lower or "technology" in lower:
                category = "technology"
            elif "business" in lower or "finance" in lower or "market" in lower or "economy" in lower:
                category = "business"
            elif "science" in lower or "discovery" in lower:
                category = "science"
            elif "india" in lower:
                category = "india"
            elif "world" in lower or "global" in lower or "international" in lower:
                category = "world"
            elif "entertainment" in lower or "movie" in lower or "cinema" in lower:
                category = "entertainment"
            elif "sports" in lower or "cricket" in lower or "football" in lower:
                category = "sports"
            else:
                topic_match = re.search(r'\b(?:news\s+(?:about|on|regarding|in|for)|latest\s+([a-zA-Z0-9\s]+?)\s+news)\b', norm_message, re.I)
                if topic_match:
                    topic = topic_match.group(1).strip() if topic_match.group(1) else None

            loc_match = re.search(r'\b(?:in|at|for|near)\s+([a-zA-Z\s]+?)(?:\s+(?:today|now|news|city|area|town))?$', norm_message.strip(), re.I)
            if loc_match:
                candidate_loc = loc_match.group(1).strip()
                ignore_locs = {'me', 'here', 'my location', 'current location', 'us', 'my area', 'town', 'my city', 'my place', 'nearby', 'near me', 'today', 'news', 'by', 'near by', 'close by', 'around here', 'around us'}
                if candidate_loc.lower() not in ignore_locs and len(candidate_loc) > 2:
                    loc_name = candidate_loc

            return {
                "reasoning": f"Detected Live News Intent (Category: {category}, Topic: {topic}, Location: {loc_name or ('device_geolocation' if is_local else None)}).",
                "intent": "news",
                "target": "get_news",
                "parameters": {
                    "category": category,
                    "topic": topic,
                    "location_name": loc_name,
                    "use_location": is_local
                }
            }

        # Maps & Places Intent Detection (MUST run before live web search / LLM)
        near_phrases = [
            "near me", "nearby", "near by", "around me", "around here", "close to me", "close by",
            "places near me", "places nearby", "places near by", "restaurants near me", "restaurants nearby", "restaurants near by",
            "coffee shops near me", "hotels near me", "hospitals near me", "hospitals nearby", "hospitals near by",
            "shops near me", "shops nearby", "shops near by", "find something near me", "find something near by",
            "what's near me", "what's near by", "what is near me", "what is near by", "nearby places", "closest", "nearest",
            "directions to", "route to", "how far is the nearest", "where is the nearest", "where is the closest",
            "find places", "find a place", "find cafes near me", "find cafes nearby", "find cafes near by", "find cafe near me",
            "find cafe nearby", "find cafe near by", "find coffee shop near me", "find coffee shops near me", "find temples near me",
            "find hospitals near me", "find hospitals nearby", "find hospitals near by", "find hospital near me", "find hospital nearby", "find hospital near by",
            "find supermarkets near me", "find supermarkets nearby", "find supermarkets near by", "find supermarket near me", "find supermarket nearby", "find supermarket near by",
            "find pharmacies near me", "what hospitals are near me", "show restaurants nearby", "restaurants around me", "shops close to me"
        ]
        
        is_near_me_trigger = any(kw in lower for kw in ["near me", "nearby", "near by", "around me", "around here", "close to me", "close by", "closest", "nearest", "places nearby", "places near by", "find places", "find a place", "close to us", "around us"])
        is_question_near = bool(re.search(r'\b(what|where|show|find|locate|search|list)\b.*\b(near|close|around|nearby|closest|nearest)\b', lower))
        is_proximity_request = is_near_me_trigger or is_question_near or any(kw in lower for kw in near_phrases)

        # Detect explicit research, comparison, policy, regulations, or nationwide web-search intent
        is_research_intent = bool(re.search(
            r'\b(?:search\s+the\s+web|search\s+web|google|browse|look\s+up\s+online|find\s+online|find\s+(?:information|info)\s+(?:about|on)|research(?:\s+into|\s+the|\s+about)?|compare|comparison|regulations?|policy|policies|guidelines?|laws?|rules?|reforms?|statistics|history\s+of|overview\s+of|article\s+about|what\s+are\s+the\s+best|which\s+are\s+the\s+best|top\s+\d+|best\s+[a-z\s]+\s+in)\b',
            lower
        )) or bool(re.search(r'^(?:what|which|how|why)\b.*\b(best|latest|top\s+\d+|regulations?|policy|guidelines?)\b', lower))

        category_mappings = [
            (r'\b(coffee\s*shops?|filter\s*coffee|cafes?|cafeterias?)\b', 'cafe'),
            (r'\b(hospitals?|clinics?|nursing\s*homes?|doctors?|medical\s*centers?|health\s*centers?|emergency\s*care)\b', 'hospital'),
            (r'\b(temples?|kovils?|mandirs?|churches?|mosques?|masjids?|places?\s*of\s*worship|shrines?)\b', 'temple'),
            (r'\b(super\s*markets?|hypermarkets?|departmental\s*stores?|grocery\s*stores?|groceries|provision\s*stores?|grocery|maligai\s*stores?)\b', 'supermarket'),
            (r'\b(restaurants?|dining|food\s*courts?|eatery|eateries|biryani|pizzas?|burgers?|dhabas?|mess)\b', 'restaurant'),
            (r'\b(pharmac(?:y|ies)|chemists?|medical\s*shops?|drug\s*stores?|medicines?)\b', 'pharmacy'),
            (r'\b(hotels?|resorts?|lodges?|lodgings?|stays?|motels?|guest\s*houses?|inns?)\b', 'hotel'),
            (r'\b(banks?)\b', 'bank'),
            (r'\b(atms?|cash\s*machines?)\b', 'ATM'),
            (r'\b(petrol\s*pumps?|petrol\s*stations?|gas\s*stations?|fuel\s*stations?|petrol\s*bunks?|ev\s*charging)\b', 'petrol pump'),
            (r'\b(malls?|shopping\s*malls?|shopping\s*centers?|shopping\s*complex)\b', 'mall'),
            (r'\b(baker(?:y|ies)|cake\s*shops?|pastr(?:y|ies)|sweet\s*shops?)\b', 'bakery'),
            (r'\b(shops?|stores?)\b', 'shop'),
            (r'\b(places?|spots?|locations?|attractions?|tourist\s*places?)\b', 'place')
        ]
        
        matched_category = None
        for pat, c_name in category_mappings:
            if re.search(pat, lower):
                matched_category = c_name
                break
        
        is_map_request = (workspace == "maps") or \
                         is_proximity_request or \
                         (matched_category is not None and not is_research_intent and (any(loc_word in lower for loc_word in [" in ", " at ", " near ", " near me", " near by"]) or lower.startswith("find ") or lower.startswith("show ") or lower.startswith("where ") or lower.startswith("locate ")))
        
        if is_map_request:
            is_nearest = any(w in lower for w in ["nearest", "closest", "how far is the nearest", "where is the nearest", "where is the closest"])
            is_directions = any(w in lower for w in ["directions", "direction", "route to", "how to reach", "navigate to", "guide me to"])
            
            # Extract normalized category
            cat = matched_category or "place"
            if not matched_category:
                find_match = re.search(r'(?:find|search|where is|locate|show|list)\s+([a-zA-Z\s]+?)\s+(?:near\s+me|nearby|near\s+by|around\s+me|close\s+to\s+me|around\s+here|close\s+by)', lower)
                if find_match:
                    cat = find_match.group(1).strip()
                else:
                    near_match = re.search(r'([a-zA-Z\s]+?)\s+(?:near\s+me|nearby|near\s+by|around\s+me|close\s+to\s+me|close\s+by)', lower)
                    if near_match:
                        cat = near_match.group(1).strip()

            # Extract explicit location name (e.g. "in Coimbatore", "in Chennai", "in Salem", "near Attur")
            loc_name = None
            ignore_locs = {
                'me', 'here', 'my location', 'current location', 'us', 'my area', 
                'town', 'neighborhood', 'my place', 'my city', 'nearby', 'near me',
                'by', 'near by', 'close by', 'around here', 'around us', 'around',
                'close', 'this location', 'our location', 'our area'
            }
            
            in_match = re.search(r'\bin\s+([a-zA-Z0-9\s,.\-]+?)(?:\s+(?:near\s+me|nearby|near\s+by|city|area|town))?$', norm_message.strip(), re.I)
            if in_match:
                extracted = in_match.group(1).strip(' .,')
                if extracted.lower() not in ignore_locs and len(extracted) > 1:
                    loc_name = extracted

            if not loc_name:
                at_match = re.search(r'\b(?:at|around)\s+([a-zA-Z0-9\s,.\-]+?)(?:\s+(?:near\s+me|nearby|near\s+by|city|area|town))?$', norm_message.strip(), re.I)
                if at_match:
                    extracted = at_match.group(1).strip(' .,')
                    if extracted.lower() not in ignore_locs and len(extracted) > 1:
                        loc_name = extracted

            if not loc_name:
                # Proximity phrase check: ensure adverbials like "near by" or "close by" are never treated as locations
                if not re.search(r'\b(?:near\s+by|close\s+by|around\s+here|around\s+us)\s*$', norm_message.strip(), re.I):
                    near_match = re.search(r'\bnear\s+([a-zA-Z0-9\s,.\-]+?)(?:\s+(?:city|area|town))?$', norm_message.strip(), re.I)
                    if near_match:
                        extracted = near_match.group(1).strip(' .,')
                        if extracted.lower() not in ignore_locs and len(extracted) > 1:
                            loc_name = extracted

            if loc_name and loc_name.lower() in ignore_locs:
                loc_name = None

            clean_query = cat
            return {
                "reasoning": f"Detected Maps/Places intent for '{cat}' (Location: {loc_name or 'device_geolocation'}, Nearest: {is_nearest}, Directions: {is_directions}).",
                "intent": "maps_places",
                "target": "search_places",
                "parameters": {
                    "query": clean_query,
                    "category": cat,
                    "location_name": loc_name,
                    "is_nearest": is_nearest,
                    "is_directions": is_directions
                }
            }

        # Real-time Web Search / Current Information Intent (General Knowledge / Live Info)
        from core.research.query_optimizer import QueryOptimizer
        if workspace == "research":
            return {
                "reasoning": "Detected explicit research workspace routing signal.",
                "intent": "current_information",
                "target": "live_search",
                "parameters": {"query": message}
            }

        if QueryOptimizer.is_freshness_required(message, history=history):
            return {
                "reasoning": "Detected real-time / current information query.",
                "intent": "current_information",
                "target": "live_search",
                "parameters": {"query": message}
            }

        search_triggers = [
            r'^(?:search(?:\s+the\s+web)?(?:\s+for|\s+about)?|google|look\s+up|find\s+(?:information|info)\s+(?:about|on)|web\s+search)\s+(.*)',
            r'^(?:what\s+(?:is|are)\s+the\s+(?:latest|current|best)\s+(?:news|price|weather|score|update|regulations?|policy|policies|hospitals?|cafes?|places?)|latest\s+(?:news|hospital|healthcare|policy)?(?:\s+about|\s+on|\s+regulations?|\s+changes?)?)\s*(.*)',
            r'^(?:find\s+out\s+about|check\s+online\s+for)\s+(.*)',
            r'^(?:research(?:\s+into|\s+the|\s+about)?|find\s+current\s+sources\s+(?:about|on))\s+(.*)',
            r'^(?:compare(?:\s+the)?|comparison\s+of)\s+(.*)',
            r'^(?:what\s+are\s+the\s+best|which\s+are\s+the\s+best)\s+(.*)',
            r'.*\b(?:hospital\s+regulations?|healthcare\s+policy|policy\s+changes?)\b.*'
        ]
        for pattern in search_triggers:
            s_match = re.search(pattern, message, re.I)
            if s_match:
                q = s_match.group(1).strip() if s_match.groups() and s_match.group(1) else message
                if not q:
                    q = message
                return {
                    "reasoning": f"Detected real-time web search request for '{q}'.",
                    "intent": "current_information",
                    "target": "live_search",
                    "parameters": {"query": q}
                }

        # Optical Character Recognition (OCR) Intent
        ocr_triggers = [
            r'^(?:can\s+you\s+)?(?:read|scan|transcribe|ocr)\s+(?:this\s+|the\s+)?(?:image|picture|photo|document|receipt|note|page|file|text)',
            r'^(?:what\s+does\s+(?:this\s+|the\s+)?(?:image|picture|photo|document|receipt|note|text)\s+say|what\'s\s+written\s+(?:in|on)\s+(?:this|the)\s+(?:image|picture|photo))',
            r'^(?:extract\s+(?:the\s+)?text\s+from\s+(?:this\s+|the\s+)?(?:image|picture|photo|document|file))',
            r'^(?:read\s+the\s+text|what\s+is\s+written\s+here|can\s+you\s+read\s+this)',
        ]
        if any(re.search(pat, lower) for pat in ocr_triggers):
            return {
                "reasoning": "Detected OCR / image text reading request.",
                "intent": "ocr",
                "target": "read_image_text",
                "parameters": {"query": message}
            }

        # AI Image Generation Intent
        img_gen_triggers = [
            r'^(?:generate|create|make|draw|render|paint)\s+(?:an?\s+)?(?:image|picture|photo|illustration|art|visual|wallpaper|render)\s+(?:of\s+|for\s+)?(.+)',
            r'^(?:generate|draw|paint|render)\s+(.+)\s+(?:image|picture|photo|wallpaper|art)$'
        ]
        for pat in img_gen_triggers:
            img_m = re.search(pat, message, re.I)
            if img_m:
                prompt_text = img_m.group(1).strip() if img_m.groups() and img_m.group(1) else message
                return {
                    "reasoning": f"Detected image generation request for '{prompt_text}'.",
                    "intent": "image_generation",
                    "target": "generate_image",
                    "parameters": {"query": prompt_text, "prompt": prompt_text}
                }

        # Open / Launch Apps
        if "open " in lower or "launch " in lower:
            app_match = re.search(r'(?:open|launch)\s+([a-zA-Z0-9_\-\s]+)', message, re.I)
            app_name = app_match.group(1).strip() if app_match else ""
            device = "phone" if any(kw in lower for kw in phone_keywords) else "laptop"
            return {
                "reasoning": f"Detected app launch request for {app_name} on {device}.",
                "intent": "automation",
                "target": "open_app",
                "parameters": {
                    "device": device,
                    "app_name": app_name
                }
            }

        return {
            "reasoning": reasoning,
            "intent": intent,
            "target": target,
            "parameters": parameters
        }

intent_recognizer = IntentRecognizer()

