import os
import ipaddress
import re
import time
import urllib.parse
import threading
import socket
from typing import Dict, Any, Optional, List, Tuple, Union, Set

import urllib3
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.poolmanager import PoolManager
from urllib3.exceptions import NewConnectionError

import requests
from requests.adapters import HTTPAdapter

from core.providers.base import BaseSearchProvider, assert_network_egress_allowed

# =====================================================================
# ENGINE PROFILES CONFIGURATION
# =====================================================================

# Fast profile: Proven healthy engines with high relevance and sub-2s response times
SEARXNG_FAST_ENGINES: List[str] = [
    "google cse",
    "wikipedia",
    "wikidata",
]

# Deep profile: Broader engine set for deep scientific & technical research
SEARXNG_DEEP_ENGINES: List[str] = [
    "google cse",
    "wikipedia",
    "wikidata",
    "arxiv",
]

# Default Cooldown duration for engines reporting errors or poor relevance
ENGINE_COOLDOWN_SEC: int = int(os.environ.get("SEARXNG_ENGINE_COOLDOWN_SEC", "300"))


# =====================================================================
# RELEVANCE SCORING ALGORITHM
# =====================================================================

STOP_WORDS: Set[str] = {
    'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an', 'and',
    'any', 'are', 'aren\'t', 'as', 'at', 'be', 'because', 'been', 'before', 'being',
    'below', 'between', 'both', 'but', 'by', 'can', 'can\'t', 'cannot', 'could',
    'couldn\'t', 'did', 'didn\'t', 'do', 'does', 'doesn\'t', 'doing', 'don\'t',
    'down', 'during', 'each', 'few', 'for', 'from', 'further', 'had', 'hadn\'t',
    'has', 'hasn\'t', 'have', 'haven\'t', 'having', 'he', 'he\'d', 'he\'ll', 'he\'s',
    'her', 'here', 'here\'s', 'hers', 'herself', 'him', 'himself', 'his', 'how',
    'how\'s', 'i', 'i\'d', 'i\'ll', 'i\'m', 'i\'ve', 'if', 'in', 'into', 'is',
    'isn\'t', 'it', 'it\'s', 'its', 'itself', 'let\'s', 'me', 'more', 'most',
    'mustn\'t', 'my', 'myself', 'no', 'nor', 'not', 'of', 'off', 'on', 'once',
    'only', 'or', 'other', 'ought', 'our', 'ours', 'ourselves', 'out', 'over',
    'own', 'same', 'shan\'t', 'she', 'she\'d', 'she\'ll', 'she\'s', 'should',
    'shouldn\'t', 'so', 'some', 'such', 'than', 'that', 'that\'s', 'the', 'their',
    'theirs', 'them', 'themselves', 'then', 'there', 'there\'s', 'these', 'they',
    'they\'d', 'they\'ll', 'they\'re', 'they\'ve', 'this', 'those', 'through', 'to',
    'too', 'under', 'until', 'up', 'very', 'was', 'wasn\'t', 'we', 'we\'d', 'we\'ll',
    'we\'re', 'we\'ve', 'were', 'weren\'t', 'what', 'what\'s', 'when', 'when\'s',
    'where', 'where\'s', 'which', 'while', 'who', 'who\'s', 'whom', 'why', 'why\'s',
    'with', 'won\'t', 'would', 'wouldn\'t', 'you', 'you\'d', 'you\'ll', 'you\'re',
    'you\'ve', 'your', 'yours', 'yourself', 'yourselves'
}


def tokenize(text: str) -> List[str]:
    """Tokenizes alphanumeric terms splitting on whitespace, hyphens, and punctuation."""
    if not text:
        return []
    cleaned = text.lower()
    tokens = re.findall(r'[a-z0-9]+', cleaned)
    return tokens


def extract_meaningful_tokens(query: str) -> List[str]:
    """Extracts non-stopword tokens from query."""
    tokens = tokenize(query)
    meaningful = [t for t in tokens if t not in STOP_WORDS and len(t) > 1]
    return meaningful or tokens


def extract_key_phrases(tokens: List[str]) -> List[str]:
    """Extracts 2-word and 3-word consecutive phrases for exact matching."""
    phrases = []
    if len(tokens) >= 2:
        for i in range(len(tokens) - 1):
            phrases.append(f"{tokens[i]} {tokens[i+1]}")
    if len(tokens) >= 3:
        for i in range(len(tokens) - 2):
            phrases.append(f"{tokens[i]} {tokens[i+1]} {tokens[i+2]}")
    return phrases


def stem_token(word: str) -> str:
    """Basic normalization for plurals and common suffixes without heavy external dependencies."""
    w = word.lower().strip()
    if w.endswith('ies') and len(w) > 4:
        return w[:-3] + 'y'
    if w.endswith('es') and len(w) > 4 and w[-3] in ('s', 'x', 'z', 'c', 'h'):
        return w[:-2]
    if w.endswith('s') and not w.endswith('ss') and len(w) > 3:
        return w[:-1]
    return w


def score_result_relevance(query: str, result: Dict[str, Any]) -> float:
    """
    Deterministic, high-precision relevance scoring function (0.0 to 1.0).
    Evaluates:
      - Title token overlap (weight ~0.40)
      - Snippet token overlap (weight ~0.35)
      - Exact phrase matches (+0.15 to +0.25 bonus)
      - Core anchor keyword coverage (strong penalty if core query subjects are absent)
      - URL and domain relevance (weight ~0.10)
    """
    if not query or not result:
        return 0.0

    query_tokens = extract_meaningful_tokens(query)
    if not query_tokens:
        return 0.50

    title_raw = (result.get("title") or "").strip().lower()
    snippet_raw = (result.get("snippet") or result.get("content") or "").strip().lower()
    url_raw = (result.get("url") or "").strip().lower()
    domain_raw = (result.get("domain") or "").strip().lower()

    # Normalized text for phrase matching
    title_clean = re.sub(r'[^a-z0-9\s]', ' ', title_raw)
    snippet_clean = re.sub(r'[^a-z0-9\s]', ' ', snippet_raw)

    title_tokens = set(tokenize(title_raw))
    title_stems = set(stem_token(t) for t in title_tokens)

    snippet_tokens = set(tokenize(snippet_raw))
    snippet_stems = set(stem_token(t) for t in snippet_tokens)

    url_domain_tokens = set(tokenize(f"{url_raw} {domain_raw}"))
    url_domain_stems = set(stem_token(t) for t in url_domain_tokens)

    combined_tokens = title_tokens.union(snippet_tokens).union(url_domain_tokens)
    combined_stems = title_stems.union(snippet_stems).union(url_domain_stems)

    # 1. Token Overlap Calculations
    title_matches = sum(1 for t in query_tokens if (t in title_tokens or stem_token(t) in title_stems))
    snippet_matches = sum(1 for t in query_tokens if (t in snippet_tokens or stem_token(t) in snippet_stems))
    url_matches = sum(1 for t in query_tokens if (t in url_domain_tokens or stem_token(t) in url_domain_stems))
    total_matched = sum(1 for t in query_tokens if (t in combined_tokens or stem_token(t) in combined_stems))

    title_ratio = title_matches / len(query_tokens)
    snippet_ratio = snippet_matches / len(query_tokens)
    url_ratio = url_matches / len(query_tokens)
    combined_ratio = total_matched / len(query_tokens)

    # 2. Anchor Subject Penalty: If less than 20% of query keywords appear anywhere, severely penalize
    if combined_ratio < 0.20 and len(query_tokens) >= 2:
        return round(combined_ratio * 0.20, 3)

    score = (
        (title_ratio * 0.40) +
        (snippet_ratio * 0.35) +
        (url_ratio * 0.10) +
        (combined_ratio * 0.15)
    )

    # 3. Exact Phrase Match Bonus
    key_phrases = extract_key_phrases(query_tokens)
    for phrase in key_phrases:
        if phrase in title_clean:
            score += 0.20
            break
        elif phrase in snippet_clean:
            score += 0.12
            break

    # 4. Partial substring bonus for specific technical/scientific entities (e.g. "-196", "77k", "perovskite")
    for qt in query_tokens:
        if len(qt) >= 4 and (qt in title_raw or qt in snippet_raw):
            score += 0.03

    # Normalize to [0.0, 1.0]
    final_score = min(1.0, max(0.0, score))
    return round(final_score, 3)


def classify_relevance_tier(score: float) -> str:
    """Classifies a relevance score into RELEVANT, LOW RELEVANCE, or IRRELEVANT."""
    if score >= 0.45:
        return "RELEVANT"
    elif score >= 0.25:
        return "LOW RELEVANCE"
    else:
        return "IRRELEVANT"


# =====================================================================
# ENGINE HEALTH & QUALITY TRACKER
# =====================================================================

class SearXNGEngineHealthTracker:
    """
    Thread-safe in-memory tracker for SearXNG upstream engine health and quality.
    Tracks technical unresponsiveness (CAPTCHAs, 429s, timeouts) and semantic relevance.
    Temporarily cooldowns engines that fail technically or produce consistently poor relevance.
    """

    def __init__(self, cooldown_sec: int = ENGINE_COOLDOWN_SEC):
        self.cooldown_sec = cooldown_sec
        self._lock = threading.Lock()
        self.engine_health: Dict[str, Dict[str, Any]] = {}
        self.engine_quality: Dict[str, Dict[str, Any]] = {}
        self.engine_latencies: Dict[str, List[float]] = {}
        self.engine_call_history: Dict[str, List[bool]] = {}

    def record_engine_unresponsive(self, engine: str, reason: str = ""):
        clean_name = (engine or "").lower().strip()
        if not clean_name:
            return
        now = time.time()
        with self._lock:
            state = self.engine_health.setdefault(clean_name, {
                "fail_count": 0,
                "cooldown_until": 0.0,
                "last_error": "",
                "last_failed_at": 0.0
            })
            state["fail_count"] += 1
            state["last_error"] = str(reason)[:200]
            state["last_failed_at"] = now
            state["cooldown_until"] = now + self.cooldown_sec
            hist = self.engine_call_history.setdefault(clean_name, [])
            hist.append(False)
            if len(hist) > 20:
                hist.pop(0)

    def record_engine_success(self, engine: str):
        clean_name = (engine or "").lower().strip()
        if not clean_name:
            return
        with self._lock:
            if clean_name in self.engine_health:
                state = self.engine_health[clean_name]
                if time.time() >= state.get("cooldown_until", 0.0):
                    state["fail_count"] = 0
                    state["last_error"] = ""
            hist = self.engine_call_history.setdefault(clean_name, [])
            hist.append(True)
            if len(hist) > 20:
                hist.pop(0)

    def record_engine_latency(self, engine: str, latency_ms: float):
        clean_name = (engine or "").lower().strip()
        if not clean_name:
            return
        with self._lock:
            lats = self.engine_latencies.setdefault(clean_name, [])
            lats.append(round(float(latency_ms), 2))
            if len(lats) > 20:
                lats.pop(0)

    def get_engine_stats(self, engine: str) -> Dict[str, Any]:
        clean_name = (engine or "").lower().strip()
        with self._lock:
            history = self.engine_call_history.get(clean_name, [])
            lats = self.engine_latencies.get(clean_name, [])
            timeout_rate = round(history.count(False) / max(1, len(history)), 3) if history else 0.0
            if lats:
                sorted_lats = sorted(lats)
                mid = len(sorted_lats) // 2
                med = (sorted_lats[mid] if len(sorted_lats) % 2 != 0 else (sorted_lats[mid - 1] + sorted_lats[mid]) / 2.0)
            else:
                med = 0.0
            return {
                "recent_timeout_rate": timeout_rate,
                "recent_median_latency": round(med, 2),
                "recent_samples": len(history)
            }

    def record_engine_quality(self, engine: str, relevance_score: float):
        clean_name = (engine or "").lower().strip()
        if not clean_name:
            return
        now = time.time()
        with self._lock:
            stats = self.engine_quality.setdefault(clean_name, {
                "queries": 0,
                "total_results": 0,
                "relevant_results": 0,
                "relevance_sum": 0.0,
                "avg_relevance": 0.0,
                "low_relevance_streak": 0
            })
            stats["total_results"] += 1
            stats["relevance_sum"] += relevance_score
            if relevance_score >= 0.40:
                stats["relevant_results"] += 1
                stats["low_relevance_streak"] = 0
            else:
                stats["low_relevance_streak"] += 1

            stats["avg_relevance"] = round(stats["relevance_sum"] / max(1, stats["total_results"]), 3)

            # If an engine has >= 3 consecutive irrelevant results and avg relevance < 0.25, temporarily cooldown
            if stats["low_relevance_streak"] >= 3 and stats["avg_relevance"] < 0.25:
                state = self.engine_health.setdefault(clean_name, {
                    "fail_count": 0,
                    "cooldown_until": 0.0,
                    "last_error": "",
                    "last_failed_at": 0.0
                })
                state["cooldown_until"] = now + self.cooldown_sec
                state["last_error"] = f"Poor relevance quality (avg {stats['avg_relevance']})"

    def is_engine_healthy(self, engine: str) -> bool:
        clean_name = (engine or "").lower().strip()
        now = time.time()
        with self._lock:
            state = self.engine_health.get(clean_name)
            if state and now < state.get("cooldown_until", 0.0):
                return False
            history = self.engine_call_history.get(clean_name, [])
            if len(history) >= 3:
                timeout_rate = history.count(False) / len(history)
                if timeout_rate > 0.5:
                    return False
            lats = self.engine_latencies.get(clean_name, [])
            if len(lats) >= 3:
                sorted_lats = sorted(lats)
                mid = len(sorted_lats) // 2
                med = (sorted_lats[mid] if len(sorted_lats) % 2 != 0 else (sorted_lats[mid - 1] + sorted_lats[mid]) / 2.0)
                if med > 2500.0:  # > 2.5s
                    return False
            return True

    def get_cooldown_engines(self) -> List[str]:
        now = time.time()
        with self._lock:
            return [
                eng for eng, st in self.engine_health.items()
                if now < st.get("cooldown_until", 0.0)
            ]

    def get_healthy_engines(
        self,
        profile: str = "fast",
        custom_engines: Optional[List[str]] = None
    ) -> List[str]:
        """
        Returns a stable, ordered list of healthy engine names for the given profile,
        excluding engines currently in temporary cooldown.
        Preserves at least one working engine if all profile engines are in cooldown.
        """
        if custom_engines:
            candidates = list(custom_engines)
        elif str(profile).lower() == "deep":
            candidates = list(SEARXNG_DEEP_ENGINES)
        else:
            candidates = list(SEARXNG_FAST_ENGINES)

        healthy = [eng for eng in candidates if self.is_engine_healthy(eng)]
        if not healthy:
            # Preserve at least one candidate (e.g. google cse / wikipedia) to prevent hard outage
            return [candidates[0]] if candidates else ["google cse"]
        return healthy

    def get_quality_summary(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {
                eng: {
                    "total_results": st["total_results"],
                    "relevant_results": st["relevant_results"],
                    "avg_relevance": st["avg_relevance"]
                }
                for eng, st in self.engine_quality.items()
            }

    def get_health_status(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            status = {}
            for eng, st in self.engine_health.items():
                in_cooldown = now < st.get("cooldown_until", 0.0)
                rem_sec = round(max(0.0, st.get("cooldown_until", 0.0) - now), 1) if in_cooldown else 0.0
                status[eng] = {
                    "fail_count": st.get("fail_count", 0),
                    "in_cooldown": in_cooldown,
                    "cooldown_remaining_sec": rem_sec,
                    "last_error": st.get("last_error", "")
                }
            return status

    def clear(self):
        with self._lock:
            self.engine_health.clear()
            self.engine_quality.clear()
            self.engine_latencies.clear()
            self.engine_call_history.clear()


# Global Singleton Engine Health Tracker
engine_health_tracker = SearXNGEngineHealthTracker()


def get_healthy_engines(profile: str = "fast", custom_engines: Optional[List[str]] = None) -> List[str]:
    """Reusable helper to obtain healthy engines for a requested profile."""
    return engine_health_tracker.get_healthy_engines(profile=profile, custom_engines=custom_engines)


def parse_unresponsive_engines(raw_unresponsive: Any) -> List[Tuple[str, str]]:
    """Parses raw unresponsive engines from SearXNG JSON response."""
    results: List[Tuple[str, str]] = []
    if isinstance(raw_unresponsive, list):
        for item in raw_unresponsive:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                eng_name = str(item[0]).strip()
                reason = str(item[1]).strip()
                results.append((eng_name, reason))
            elif isinstance(item, (list, tuple)) and len(item) == 1:
                results.append((str(item[0]).strip(), "unresponsive"))
            elif isinstance(item, str):
                results.append((item.strip(), "unresponsive"))
            elif isinstance(item, dict):
                eng_name = str(item.get("name") or item.get("engine") or "").strip()
                reason = str(item.get("error") or item.get("reason") or "unresponsive").strip()
                if eng_name:
                    results.append((eng_name, reason))
    return results


def sanitize_unresponsive_engines(unresponsive_list: List[Tuple[str, str]]) -> List[Dict[str, str]]:
    """Sanitizes unresponsive engines list for safe logging and telemetry (strips secrets/tokens)."""
    sanitized = []
    for eng, reason in unresponsive_list:
        clean_reason = re.sub(r'(api_key|apiKey|token|secret|password|key)=([^\s&]+)', r'\1=REDACTED', reason, flags=re.IGNORECASE)
        sanitized.append({
            "engine": eng,
            "reason": clean_reason[:150]
        })
    return sanitized


# =====================================================================
# SSRF & DNS REBINDING PROTECTION ARCHITECTURE
# =====================================================================

_dns_pinning_lock = threading.Lock()
_pinned_host_ips: Dict[str, Set[str]] = {}


def pin_authorized_dns(host: str, ips: Set[str]) -> None:
    """Thread-safe pinning of validated resolved IP addresses for a host."""
    with _dns_pinning_lock:
        _pinned_host_ips[host.lower()] = set(ips)


def get_pinned_dns(host: str) -> Optional[Set[str]]:
    """Retrieves pinned authorized IP addresses for a host."""
    with _dns_pinning_lock:
        ips = _pinned_host_ips.get(host.lower())
        return set(ips) if ips else None


def clear_pinned_dns() -> None:
    """Clears all pinned DNS host mappings."""
    with _dns_pinning_lock:
        _pinned_host_ips.clear()


def is_ip_prohibited(ip_val: Union[str, ipaddress.IPv4Address, ipaddress.IPv6Address]) -> Tuple[bool, Optional[str]]:
    """
    Validates whether an IP address is in a prohibited or dangerous subnet:
    - Cloud metadata (169.254.169.254)
    - Link-local (169.254.0.0/16, fe80::/10)
    - Unspecified (0.0.0.0, ::)
    - Multicast (224.0.0.0/4, ff00::/8)
    - Broadcast (255.255.255.255)
    - Current network (0.0.0.0/8)
    - IPv4-mapped representations of prohibited IPv4 addresses
    """
    try:
        if isinstance(ip_val, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
            ip_obj = ip_val
        else:
            cleaned = str(ip_val).strip().strip("[]")
            ip_obj = ipaddress.ip_address(cleaned)
    except ValueError as e:
        return True, f"Invalid IP address format: {e}"

    # Check IPv4-mapped IPv6 address (e.g. ::ffff:169.254.169.254)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        mapped_prohib, mapped_reason = is_ip_prohibited(ip_obj.ipv4_mapped)
        if mapped_prohib:
            return True, f"IPv4-mapped prohibited address: {mapped_reason}"

    # Cloud metadata explicit IP
    if str(ip_obj) == "169.254.169.254":
        return True, "Cloud metadata IP (169.254.169.254) is prohibited"

    # Link-local
    if ip_obj.is_link_local:
        return True, f"Link-local IP ({ip_obj}) is prohibited"

    # Unspecified
    if ip_obj.is_unspecified:
        return True, f"Unspecified IP ({ip_obj}) is prohibited"

    # Multicast
    if ip_obj.is_multicast:
        return True, f"Multicast IP ({ip_obj}) is prohibited"

    # Broadcast
    if str(ip_obj) == "255.255.255.255":
        return True, "Broadcast IP (255.255.255.255) is prohibited"

    # 0.0.0.0/8 current network
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in ipaddress.ip_network("0.0.0.0/8"):
        return True, f"Current network IP ({ip_obj}) is prohibited"

    return False, None


def parse_allowed_hosts_config() -> List[Dict[str, Any]]:
    """
    Parses the explicit endpoint allowlist.
    Always includes standard local loopback on SearXNG default port 8888.
    Additional endpoints may be specified via SEARXNG_ALLOWED_HOSTS (comma-separated).
    Validates complete identity: scheme, host, and port.
    """
    allowed = [
        {"scheme": "http", "host": "127.0.0.1", "port": 8888},
        {"scheme": "http", "host": "localhost", "port": 8888},
        {"scheme": "http", "host": "::1", "port": 8888},
    ]

    env_val = os.environ.get("SEARXNG_ALLOWED_HOSTS", "").strip()
    if not env_val:
        return allowed

    entries = [e.strip() for e in env_val.split(",") if e.strip()]
    for entry in entries:
        if "://" in entry:
            try:
                parsed = urllib.parse.urlsplit(entry)
                scheme = parsed.scheme.lower()
                host = parsed.hostname.lower() if parsed.hostname else ""
                port = parsed.port or (443 if scheme == "https" else 80)
                if host:
                    allowed.append({"scheme": scheme, "host": host, "port": port})
            except Exception:
                pass
        else:
            parts = entry.split(":")
            if len(parts) == 2:
                host = parts[0].strip().lower().strip("[]")
                try:
                    port = int(parts[1].strip())
                except ValueError:
                    port = 8888
                allowed.append({"scheme": "http", "host": host, "port": port})
                allowed.append({"scheme": "https", "host": host, "port": port})
            elif len(parts) == 1:
                host = parts[0].strip().lower().strip("[]")
                allowed.append({"scheme": "http", "host": host, "port": 8888})
                allowed.append({"scheme": "https", "host": host, "port": 8888})
    return allowed


def is_endpoint_allowed(scheme: str, host: str, port: int) -> bool:
    """Matches an endpoint against the configured explicit allowlist."""
    clean_host = host.lower().strip("[]")
    clean_scheme = scheme.lower()
    allowed_list = parse_allowed_hosts_config()

    for item in allowed_list:
        item_host = item["host"].lower().strip("[]")
        item_scheme = item["scheme"].lower()
        item_port = item["port"]

        if item_scheme != clean_scheme:
            continue
        if item_port != port:
            continue
        if item_host == clean_host:
            return True
        # Allow loopback aliases interchangeably on the authorized loopback port
        if clean_host in ("127.0.0.1", "localhost", "::1") and item_host in ("127.0.0.1", "localhost", "::1"):
            return True

    return False


def is_peer_ip_authorized_for_host(host: str, peer_ip: str) -> Tuple[bool, Optional[str]]:
    """
    Verifies that the actual connected peer IP is safe and authorized for the target host.
    Blocks DNS rebinding where a domain was allowlisted but rebound to an unauthorized IP.
    """
    clean_peer = str(peer_ip).strip("[]")
    prohibited, reason = is_ip_prohibited(clean_peer)
    if prohibited:
        return False, f"Prohibited peer IP: {reason}"

    clean_host = host.lower().strip("[]")

    # If host is loopback identifier, peer MUST be a loopback IP
    if clean_host in ("127.0.0.1", "localhost", "::1"):
        try:
            peer_obj = ipaddress.ip_address(clean_peer)
            if peer_obj.is_loopback:
                return True, None
            return False, f"Expected loopback peer for '{clean_host}', got non-loopback {peer_ip}"
        except ValueError:
            return False, f"Invalid peer IP format: {peer_ip}"

    # If host is an IP literal
    try:
        host_ip_obj = ipaddress.ip_address(clean_host)
        peer_obj = ipaddress.ip_address(clean_peer)
        if host_ip_obj == peer_obj:
            return True, None
        return False, f"Peer IP {peer_ip} does not match host IP literal {clean_host}"
    except ValueError:
        pass

    # Host is a domain name: verify against pinned authorized IPs
    pinned = get_pinned_dns(clean_host)
    if pinned:
        if clean_peer in pinned:
            return True, None
        return False, f"Peer IP {peer_ip} not among pinned authorized IPs {pinned} for host '{clean_host}'"

    # If not pinned, domain was never validated
    return False, f"Host '{clean_host}' has no validated DNS pins"


def _validate_and_guard_connection(conn: Union[HTTPConnection, HTTPSConnection], sock: socket.socket) -> socket.socket:
    """
    Validates that a newly established socket's peer IP is authorized and safe.
    Enforces a single, clearly owned cleanup path: closes the socket exactly once on any rejection or failure.
    """
    try:
        peer_ip = sock.getpeername()[0]
        clean_peer = str(peer_ip).strip("[]")
        is_prohib, reason = is_ip_prohibited(clean_peer)
        if is_prohib:
            raise NewConnectionError(conn, f"SSRF/DNS rebinding blocked: Connected peer IP {clean_peer} is prohibited ({reason})")

        is_auth, auth_err = is_peer_ip_authorized_for_host(conn.host, clean_peer)
        if not is_auth:
            raise NewConnectionError(conn, f"DNS rebinding blocked: Connected peer IP {clean_peer} is not authorized for host '{conn.host}': {auth_err}")
        return sock
    except BaseException:
        try:
            sock.close()
        except Exception:
            pass
        raise


class ValidatedHTTPConnection(HTTPConnection):
    """HTTPConnection subclass that verifies the actual connected peer IP to prevent SSRF and DNS rebinding."""
    def _new_conn(self) -> socket.socket:
        sock = super()._new_conn()
        return _validate_and_guard_connection(self, sock)


class ValidatedHTTPSConnection(HTTPSConnection):
    """HTTPSConnection subclass that verifies the actual connected peer IP while preserving TLS SNI and cert checks."""
    def _new_conn(self) -> socket.socket:
        sock = super()._new_conn()
        return _validate_and_guard_connection(self, sock)


class ValidatedHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = ValidatedHTTPConnection


class ValidatedHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = ValidatedHTTPSConnection


class ValidatedPoolManager(PoolManager):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pool_classes_by_scheme = {
            "http": ValidatedHTTPConnectionPool,
            "https": ValidatedHTTPSConnectionPool,
        }


class ValidatedHTTPAdapter(HTTPAdapter):
    """HTTPAdapter using ValidatedPoolManager to enforce peer IP verification on every new connection."""
    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        self.poolmanager = ValidatedPoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs
        )


def validate_searxng_endpoint(url: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Validates a SearXNG endpoint URL for scheme, format, allowlist authorization, and SSRF/DNS rebinding safety.
    Rejects:
    - Empty or non-string URLs
    - Non-HTTP/HTTPS schemes
    - Embedded userinfo credentials (user:pass@host)
    - Missing hostnames or invalid ports (<1 or >65535)
    - Cloud metadata IP addresses (169.254.169.254, metadata.google.internal)
    - Link-local IP ranges (169.254.0.0/16, fe80::/10)
    - Unspecified IP addresses (0.0.0.0, ::)
    - Broadcast and multicast IP addresses
    - Endpoints not in the explicit allowlist (SEARXNG_ALLOWED_HOSTS or default loopback:8888)
    - Domain names resolving to prohibited IP addresses
    """
    if not url or not isinstance(url, str) or not url.strip():
        return False, "Missing or empty endpoint URL"
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except Exception as e:
        return False, f"Malformed URL: {e}"

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return False, f"Invalid scheme '{parsed.scheme}': only http and https are allowed"

    # Userinfo check
    if parsed.username or parsed.password or ("@" in (parsed.netloc.split(":")[0] if parsed.netloc else "")) or ("@" in url.split("/")[2] if len(url.split("/")) > 2 else False):
        return False, "User credentials in URL are prohibited"

    if not parsed.hostname:
        return False, "Missing hostname in endpoint URL"

    host = parsed.hostname.lower().strip()

    # Port range validation
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as pe:
        return False, f"Invalid port: {pe}"

    if not (1 <= port <= 65535):
        return False, f"Port out of range: {port}"

    # Cloud metadata patterns
    metadata_patterns = [
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.internal",
        "instance-data"
    ]
    if any(m in host for m in metadata_patterns):
        return False, f"SSRF blocked: access to cloud metadata service '{host}' is prohibited"

    if host.startswith("169.254."):
        return False, f"SSRF blocked: link-local host '{host}' is prohibited"

    # Check if host is an IP literal
    is_ip = False
    clean_host = host.strip("[]")
    try:
        ip_obj = ipaddress.ip_address(clean_host)
        is_ip = True
        prohibited, reason = is_ip_prohibited(ip_obj)
        if prohibited:
            return False, f"SSRF blocked: {reason}"
    except ValueError:
        pass

    # Check allowlist authorization
    if not is_endpoint_allowed(scheme, host, port):
        if host in ("127.0.0.1", "localhost", "::1"):
            return False, f"Unauthorized endpoint: port {port} is not authorized for loopback (default: 8888; configure SEARXNG_ALLOWED_HOSTS to allow other ports)"
        return False, f"Unauthorized endpoint: '{scheme}://{host}:{port}' is not in authorized allowlist (SEARXNG_ALLOWED_HOSTS)"

    # For domain names (including localhost), resolve DNS and validate all A/AAAA records
    if not is_ip:
        try:
            res = socket.getaddrinfo(host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
            resolved_ips = set()
            for r in res:
                sockaddr = r[4]
                ip_str = sockaddr[0]
                clean_ip = ip_str.strip("[]")
                prohib, reason = is_ip_prohibited(clean_ip)
                if prohib:
                    return False, f"SSRF/DNS rebinding blocked: domain '{host}' resolved to prohibited IP '{clean_ip}' ({reason})"
                resolved_ips.add(clean_ip)
            if not resolved_ips:
                return False, f"Cannot resolve hostname '{host}'"
            pin_authorized_dns(host, resolved_ips)
        except socket.gaierror as ge:
            return False, f"DNS resolution failed for '{host}': {ge}"

    return True, None


# =====================================================================
# SEARXNG PROVIDER IMPLEMENTATION
# =====================================================================

class SearxNGProvider(BaseSearchProvider):
    """
    Local SearXNG provider for NEXUS with Fast Profiles, Relevance Scoring,
    Dynamic Engine Health Tracking, and Mode-Specific Latency Budgets.
    """
    _global_down_until: float = 0.0

    def __init__(self, tracker: Optional[SearXNGEngineHealthTracker] = None):
        self.base_url = os.environ.get(
            "SEARXNG_URL",
            "http://127.0.0.1:8888"
        ).rstrip("/")

        self.health_tracker = tracker or engine_health_tracker
        self.last_latency_ms: Optional[float] = None
        self.last_success_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self._server_down_until: float = 0.0

        # Health probe caching and synchronization
        self._health_cache_lock = threading.Lock()
        self._cached_health: Optional[Dict[str, Any]] = None
        self._cached_health_timestamp: float = 0.0
        self._health_cache_expires_at: float = 0.0
        self._health_cache_ttl: float = 300.0  # 5 minutes for healthy status
        self._failure_cache_ttl: float = 15.0  # 15 seconds for transient failures

        self._session = requests.Session()

        adapter = ValidatedHTTPAdapter(
            pool_connections=20,
            pool_maxsize=20,
            pool_block=False
        )

        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

    def clear_health_cache(self) -> None:
        """Clears the cached health-probe status."""
        with self._health_cache_lock:
            self._cached_health = None
            self._cached_health_timestamp = 0.0
            self._health_cache_expires_at = 0.0

    def reload_config(self, base_url: Optional[str] = None):
        """Reloads endpoint configuration and clears health-probe cache."""
        if base_url is not None:
            self.base_url = (base_url or "").rstrip("/")
        else:
            self.base_url = os.environ.get(
                "SEARXNG_URL",
                "http://127.0.0.1:8888"
            ).rstrip("/")
        self.clear_health_cache()

    def check_health(self, force_probe: bool = False, timeout: float = 1.5) -> Dict[str, Any]:
        """
        Standalone, bounded health-probe for SearXNG service.
        Checks reachability, HTTP response code, and latency with strict timeout (bounded <= 1.5s).
        Enforces separate connect and read timeout bounds (sum strictly <= bounded_timeout).
        Caches healthy results for 300 seconds (thread-safe); caches failure results for 15 seconds.
        """
        # Strict timeout enforcement: bounded at maximum 1.5 seconds
        bounded_timeout = min(max(0.1, float(timeout)), 1.5)
        connect_timeout = min(0.5, bounded_timeout / 2.0)
        read_timeout = round(bounded_timeout - connect_timeout, 4)
        split_timeout = (connect_timeout, read_timeout)
        now = time.time()

        if not force_probe:
            with self._health_cache_lock:
                if self._cached_health is not None and now < self._health_cache_expires_at:
                    cached_res = dict(self._cached_health)
                    cached_res["cached"] = True
                    cached_res["cache_age_sec"] = round(now - self._cached_health_timestamp, 2)
                    return cached_res

        is_valid, validation_error = validate_searxng_endpoint(self.base_url)
        if not is_valid:
            res = {
                "provider": "searxng",
                "healthy": False,
                "status": "INVALID_CONFIG",
                "status_code": None,
                "latency_ms": 0.0,
                "error": validation_error or "Invalid SearXNG configuration",
                "url": self.base_url,
                "cached": False,
                "timestamp": now,
            }
            with self._health_cache_lock:
                self._cached_health = dict(res)
                self._cached_health_timestamp = now
                self._health_cache_expires_at = now + self._failure_cache_ttl
            return res

        assert_network_egress_allowed("SearXNGProvider")
        start_t = time.perf_counter()
        try:
            response = self._session.get(
                self.base_url,
                timeout=split_timeout,
                allow_redirects=False
            )
            elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
            self.last_latency_ms = elapsed_ms

            if 200 <= response.status_code < 300:
                self.last_success_time = time.time()
                self.last_error = None
                res = {
                    "provider": "searxng",
                    "healthy": True,
                    "status": "HEALTHY",
                    "status_code": response.status_code,
                    "latency_ms": elapsed_ms,
                    "error": None,
                    "url": self.base_url,
                    "cached": False,
                    "timestamp": time.time(),
                }
                with self._health_cache_lock:
                    self._cached_health = dict(res)
                    self._cached_health_timestamp = res["timestamp"]
                    self._health_cache_expires_at = res["timestamp"] + self._health_cache_ttl
                return res
            else:
                err_msg = f"HTTP {response.status_code}"
                if getattr(response, "is_redirect", False) or (300 <= response.status_code < 400):
                    err_msg = f"Redirect rejected: HTTP {response.status_code}"
                self.last_error = err_msg
                res = {
                    "provider": "searxng",
                    "healthy": False,
                    "status": "UNHEALTHY",
                    "status_code": response.status_code,
                    "latency_ms": elapsed_ms,
                    "error": err_msg,
                    "url": self.base_url,
                    "cached": False,
                    "timestamp": time.time(),
                }
                with self._health_cache_lock:
                    self._cached_health = dict(res)
                    self._cached_health_timestamp = res["timestamp"]
                    self._health_cache_expires_at = res["timestamp"] + self._failure_cache_ttl
                return res

        except requests.exceptions.Timeout as tex:
            elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
            err_msg = f"Probe timed out after {bounded_timeout}s: {tex}"
            self.last_error = err_msg
            res = {
                "provider": "searxng",
                "healthy": False,
                "status": "TIMEOUT",
                "status_code": None,
                "latency_ms": elapsed_ms,
                "error": err_msg,
                "url": self.base_url,
                "cached": False,
                "timestamp": time.time(),
            }
            with self._health_cache_lock:
                self._cached_health = dict(res)
                self._cached_health_timestamp = res["timestamp"]
                self._health_cache_expires_at = res["timestamp"] + self._failure_cache_ttl
            return res

        except requests.exceptions.ConnectionError as cex:
            err_msg = f"Connection failed: {cex}"
            self.last_error = err_msg
            res = {
                "provider": "searxng",
                "healthy": False,
                "status": "UNREACHABLE",
                "status_code": None,
                "latency_ms": 0.0,
                "error": err_msg,
                "url": self.base_url,
                "cached": False,
                "timestamp": time.time(),
            }
            with self._health_cache_lock:
                self._cached_health = dict(res)
                self._cached_health_timestamp = res["timestamp"]
                self._health_cache_expires_at = res["timestamp"] + self._failure_cache_ttl
            return res

        except Exception as ex:
            err_msg = f"Unexpected probe error: {ex}"
            self.last_error = err_msg
            res = {
                "provider": "searxng",
                "healthy": False,
                "status": "UNREACHABLE",
                "status_code": None,
                "latency_ms": 0.0,
                "error": err_msg,
                "url": self.base_url,
                "cached": False,
                "timestamp": time.time(),
            }
            with self._health_cache_lock:
                self._cached_health = dict(res)
                self._cached_health_timestamp = res["timestamp"]
                self._health_cache_expires_at = res["timestamp"] + self._failure_cache_ttl
            return res

    def is_available(self) -> bool:
        """
        Returns True only if base_url is configured and check_health indicates healthy.
        Uses cached health status to ensure fast routing (<1ms).
        """
        if not self.base_url:
            return False
        return self.check_health(force_probe=False).get("healthy", False)

    def health_check(self) -> Dict[str, Any]:
        """Backward-compatible health check delegating to check_health()."""
        health = self.check_health(force_probe=True)
        res = {
            "status": "available" if health.get("healthy") else "unavailable",
            "provider": "searxng",
            "url": self.base_url,
            "healthy": health.get("healthy", False),
            "healthy_engines_fast": self.health_tracker.get_healthy_engines("fast"),
            "cooldown_engines": self.health_tracker.get_cooldown_engines()
        }
        if health.get("status_code") is not None:
            res["status_code"] = health["status_code"]
        if health.get("error"):
            res["error"] = health["error"]
        return res

    def apply_telemetry_deltas(self, deltas: Optional[Dict[str, Any]]) -> None:
        """Applies worker-returned telemetry and health-tracker deltas on the parent thread."""
        if not deltas or not isinstance(deltas, dict):
            return
        if deltas.get("server_down_triggered"):
            down_until = time.time() + 60.0
            self._server_down_until = down_until
            SearxNGProvider._global_down_until = down_until
        for eng_name, reason in deltas.get("unresponsive_parsed", []):
            self.health_tracker.record_engine_unresponsive(eng_name, reason)
        for eng_name in deltas.get("succeeded_engines", []):
            self.health_tracker.record_engine_success(eng_name)
        for eng_name, rel in deltas.get("engine_qualities", []):
            self.health_tracker.record_engine_quality(eng_name, rel)
        elapsed_ms = deltas.get("elapsed_ms")
        for eng_name in deltas.get("latency_engines", []):
            if elapsed_ms is not None:
                self.health_tracker.record_engine_latency(eng_name, elapsed_ms)
        if deltas.get("success_timestamp") is not None:
            if elapsed_ms is not None:
                self.last_latency_ms = elapsed_ms
            self.last_success_time = deltas["success_timestamp"]
            self.last_error = None
        elif deltas.get("last_error"):
            self.last_error = deltas["last_error"]

    def search_web(
        self,
        query: str,
        max_results: int = 4,
        profile: str = "fast",
        engines: Optional[List[str]] = None,
        timeout: Optional[float] = None,
        bypass_cache: bool = False,
        mutate_state: bool = True,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None
    ) -> Dict[str, Any]:
        return self.search(
            query=query,
            max_results=max_results,
            profile=profile,
            engines=engines,
            timeout=timeout,
            bypass_cache=bypass_cache,
            mutate_state=mutate_state,
            deadline=deadline,
            request_id=request_id
        )

    def search(
        self,
        query: str,
        max_results: int = 4,
        timeout: Optional[float] = None,
        profile: str = "fast",
        engines: Optional[List[str]] = None,
        bypass_cache: bool = False,
        mutate_state: bool = True,
        deadline: Optional[float] = None,
        request_id: Optional[str] = None,
        **kwargs
    ) -> Dict[str, Any]:

        started = time.perf_counter()
        clean_query = (query or "").strip()

        if request_id:
            from core.concurrency import cancellation_registry, RequestCanceledException
            if cancellation_registry.is_canceled(request_id):
                raise RequestCanceledException(f"Request {request_id} canceled before SearXNG dispatch.")

        deltas: Dict[str, Any] = {
            "unresponsive_parsed": [],
            "succeeded_engines": [],
            "engine_qualities": [],
            "latency_engines": [],
            "server_down_triggered": False,
            "last_error": None,
            "success_timestamp": None,
            "elapsed_ms": None,
        }

        now_ts = time.time()
        if now_ts < getattr(self, "_server_down_until", 0.0) or now_ts < getattr(SearxNGProvider, "_global_down_until", 0.0):
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            is_fast = (profile == "fast")
            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": elapsed_ms,
                "searxng_total_ms": elapsed_ms,
                "searxng_fast_ms": elapsed_ms if is_fast else 0.0,
                "searxng_deep_ms": elapsed_ms if not is_fast else 0.0,
                "profile": profile,
                "engine_count_requested": 0,
                "engines_requested": [],
                "engine_failures": 0,
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": [],
                "attempts": 0,
                "error": "SearXNG instance circuit breaker open (server down cooldown active)",
                "_telemetry_deltas": deltas,
            }

        if not clean_query:
            return {
                "provider": "searxng",
                "success": False,
                "status": "INVALID_QUERY",
                "query": clean_query,
                "results": [],
                "latency_ms": 0.0,
                "searxng_total_ms": 0.0,
                "searxng_fast_ms": 0.0,
                "searxng_deep_ms": 0.0,
                "attempts": 0,
                "error": "Query is empty",
                "_telemetry_deltas": deltas,
            }

        # Select healthy engines for the profile
        selected_engines = self.health_tracker.get_healthy_engines(
            profile=profile,
            custom_engines=engines
        )

        # Determine mode-specific default request timeout
        default_timeout = 2.0 if profile == "fast" else 3.5
        request_timeout = float(timeout) if timeout is not None else float(
            os.environ.get("SEARCH_PROVIDER_TIMEOUT", str(default_timeout))
        )
        connect_timeout = min(1.0, request_timeout)

        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return {
                    "provider": "searxng",
                    "success": False,
                    "status": "SEARCH_TIMEOUT",
                    "query": clean_query,
                    "results": [],
                    "relevant_count": 0,
                    "irrelevant_count": 0,
                    "avg_relevance": 0.0,
                    "top_relevance": 0.0,
                    "latency_ms": 0.0,
                    "searxng_total_ms": 0.0,
                    "searxng_fast_ms": 0.0,
                    "searxng_deep_ms": 0.0,
                    "profile": profile,
                    "engine_count_requested": len(selected_engines),
                    "engines_requested": selected_engines,
                    "engine_failures": 0,
                    "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                    "unresponsive_engines": [],
                    "attempts": 0,
                    "error": f"SearXNG monotonic deadline expired before dispatch (rem={rem:.3f}s <= 0.0s)",
                    "_telemetry_deltas": deltas,
                }
            request_timeout = min(request_timeout, rem)
            connect_timeout = min(connect_timeout, rem)

        params: Dict[str, Any] = {
            "q": clean_query,
            "format": "json",
            "language": "en",
            "safesearch": 1
        }
        if selected_engines:
            params["engines"] = ",".join(selected_engines)

        # Validate endpoint before search
        is_valid, validation_error = validate_searxng_endpoint(self.base_url)
        if not is_valid:
            err_msg = f"Invalid SearXNG configuration: {validation_error}"
            if mutate_state:
                self.last_error = err_msg
            else:
                deltas["last_error"] = err_msg
            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": 0.0,
                "searxng_total_ms": 0.0,
                "searxng_fast_ms": 0.0,
                "searxng_deep_ms": 0.0,
                "profile": profile,
                "engine_count_requested": len(selected_engines),
                "engines_requested": selected_engines,
                "engine_failures": 0,
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": [],
                "attempts": 0,
                "error": err_msg,
                "_telemetry_deltas": deltas,
            }

        assert_network_egress_allowed("SearXNGProvider")
        unresponsive_raw = []
        try:
            response = self._session.get(
                f"{self.base_url}/search",
                params=params,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "NEXUS-AI/1.0"
                },
                timeout=(connect_timeout, request_timeout),
                allow_redirects=False
            )

            if getattr(response, "is_redirect", False) or (300 <= response.status_code < 400):
                err_msg = f"Redirect rejected: HTTP {response.status_code}"
                if mutate_state:
                    self.last_error = err_msg
                else:
                    deltas["last_error"] = err_msg
                elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
                return {
                    "provider": "searxng",
                    "success": False,
                    "status": "SEARCH_FAILED",
                    "query": clean_query,
                    "results": [],
                    "relevant_count": 0,
                    "irrelevant_count": 0,
                    "avg_relevance": 0.0,
                    "top_relevance": 0.0,
                    "latency_ms": elapsed_ms,
                    "searxng_total_ms": elapsed_ms,
                    "searxng_fast_ms": elapsed_ms if profile == "fast" else 0.0,
                    "searxng_deep_ms": elapsed_ms if profile != "fast" else 0.0,
                    "profile": profile,
                    "engine_count_requested": len(selected_engines),
                    "engines_requested": selected_engines,
                    "engine_failures": 0,
                    "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                    "unresponsive_engines": [],
                    "attempts": 1,
                    "error": err_msg,
                    "_telemetry_deltas": deltas,
                }

            response.raise_for_status()
            data = response.json()

            # Track engine health from unresponsive_engines
            unresponsive_raw = data.get("unresponsive_engines", [])
            unresponsive_parsed = parse_unresponsive_engines(unresponsive_raw)
            if mutate_state:
                for eng_name, reason in unresponsive_parsed:
                    self.health_tracker.record_engine_unresponsive(eng_name, reason)
            else:
                deltas["unresponsive_parsed"] = list(unresponsive_parsed)

            formatted = []
            seen_urls = set()

            for item in data.get("results", []):
                url = (item.get("url") or "").strip()

                if not url.startswith(("http://", "https://")):
                    continue

                normalized_url = url.lower().rstrip("/")

                if normalized_url in seen_urls:
                    continue

                seen_urls.add(normalized_url)

                try:
                    domain = (
                        urllib.parse.urlparse(url)
                        .netloc
                        .lower()
                        .replace("www.", "")
                    )
                except Exception:
                    domain = "source"

                content = (
                    item.get("content")
                    or item.get("snippet")
                    or ""
                ).strip()[:500]

                try:
                    raw_score = float(item.get("score", 0.85))
                except Exception:
                    raw_score = 0.85

                item_engine = item.get("engine") or "searxng"
                if item_engine:
                    if mutate_state:
                        self.health_tracker.record_engine_success(item_engine)
                    else:
                        deltas["succeeded_engines"].append(item_engine)

                cand_item = {
                    "title": (item.get("title") or "Source").strip(),
                    "url": url,
                    "snippet": content,
                    "content": content,
                    "source": domain,
                    "domain": domain,
                    "published_date": (
                        item.get("publishedDate")
                        or item.get("pubdate")
                    ),
                    "published_at": (
                        item.get("publishedDate")
                        or item.get("pubdate")
                    ),
                    "score": raw_score,
                    "engine": item_engine
                }

                # Calculate Deterministic Semantic Relevance Score
                relevance = score_result_relevance(clean_query, cand_item)
                cand_item["relevance_score"] = relevance
                cand_item["relevance_tier"] = classify_relevance_tier(relevance)

                # Record quality metrics for engine
                if mutate_state:
                    self.health_tracker.record_engine_quality(item_engine, relevance)
                else:
                    deltas["engine_qualities"].append((item_engine, relevance))

                formatted.append(cand_item)

                if len(formatted) >= max_results:
                    break

            elapsed_ms = round(
                (time.perf_counter() - started) * 1000,
                2
            )
            is_fast = (profile == "fast")
            searxng_fast_ms = elapsed_ms if is_fast else 0.0
            searxng_deep_ms = elapsed_ms if not is_fast else 0.0

            sanitized_unresponsive = sanitize_unresponsive_engines(unresponsive_parsed)

            # Relevance metrics
            relevant_items = [r for r in formatted if r.get("relevance_score", 0) >= 0.35]
            avg_rel = round(sum(r.get("relevance_score", 0) for r in formatted) / max(1, len(formatted)), 3) if formatted else 0.0
            top_rel = max((r.get("relevance_score", 0) for r in formatted), default=0.0)

            if formatted:
                if mutate_state:
                    self.last_latency_ms = elapsed_ms
                    self.last_success_time = time.time()
                    self.last_error = None

                    for r in formatted:
                        eng_name = r.get("engine")
                        if eng_name:
                            self.health_tracker.record_engine_latency(eng_name, elapsed_ms)
                else:
                    deltas["elapsed_ms"] = elapsed_ms
                    deltas["success_timestamp"] = time.time()
                    deltas["latency_engines"] = [r.get("engine") for r in formatted if r.get("engine")]

                return {
                    "provider": "searxng",
                    "success": True,
                    "status": "SEARCH_SUCCESS",
                    "query": clean_query,
                    "results": formatted,
                    "relevant_count": len(relevant_items),
                    "irrelevant_count": len(formatted) - len(relevant_items),
                    "avg_relevance": avg_rel,
                    "top_relevance": top_rel,
                    "latency_ms": elapsed_ms,
                    "searxng_total_ms": elapsed_ms,
                    "searxng_fast_ms": searxng_fast_ms,
                    "searxng_deep_ms": searxng_deep_ms,
                    "profile": profile,
                    "engine_count_requested": len(selected_engines),
                    "engines_requested": selected_engines,
                    "engine_failures": len(unresponsive_parsed),
                    "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                    "unresponsive_engines": sanitized_unresponsive,
                    "attempts": 1,
                    "_telemetry_deltas": deltas,
                }

            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_EMPTY",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": elapsed_ms,
                "searxng_total_ms": elapsed_ms,
                "searxng_fast_ms": searxng_fast_ms,
                "searxng_deep_ms": searxng_deep_ms,
                "profile": profile,
                "engine_count_requested": len(selected_engines),
                "engines_requested": selected_engines,
                "engine_failures": len(unresponsive_parsed),
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": sanitize_unresponsive_engines(unresponsive_parsed),
                "attempts": 1,
                "error": "SearXNG returned no usable results",
                "_telemetry_deltas": deltas,
            }

        except (requests.exceptions.ConnectionError, requests.exceptions.ConnectTimeout) as exc:
            if mutate_state:
                self._server_down_until = time.time() + 60.0
                SearxNGProvider._global_down_until = time.time() + 60.0
            else:
                deltas["server_down_triggered"] = True
                deltas["last_error"] = f"SearXNG connection error: {exc}"
            elapsed_ms = round(
                (time.perf_counter() - started) * 1000,
                2
            )
            is_fast = (profile == "fast")

            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": elapsed_ms,
                "searxng_total_ms": elapsed_ms,
                "searxng_fast_ms": elapsed_ms if is_fast else 0.0,
                "searxng_deep_ms": elapsed_ms if not is_fast else 0.0,
                "profile": profile,
                "engine_count_requested": len(selected_engines),
                "engines_requested": selected_engines,
                "engine_failures": len(selected_engines),
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": [],
                "attempts": 1,
                "error": f"SearXNG connection error: {exc}",
                "_telemetry_deltas": deltas,
            }

        except requests.exceptions.Timeout:
            elapsed_ms = round(
                (time.perf_counter() - started) * 1000,
                2
            )
            is_fast = (profile == "fast")

            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_TIMEOUT",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": elapsed_ms,
                "searxng_total_ms": elapsed_ms,
                "searxng_fast_ms": elapsed_ms if is_fast else 0.0,
                "searxng_deep_ms": elapsed_ms if not is_fast else 0.0,
                "profile": profile,
                "engine_count_requested": len(selected_engines),
                "engines_requested": selected_engines,
                "engine_failures": 0,
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": [],
                "attempts": 1,
                "error": f"SearXNG request timed out after {request_timeout}s",
                "_telemetry_deltas": deltas
            }

        except Exception as exc:
            if not mutate_state:
                deltas["last_error"] = str(exc)
            elapsed_ms = round(
                (time.perf_counter() - started) * 1000,
                2
            )
            is_fast = (profile == "fast")

            return {
                "provider": "searxng",
                "success": False,
                "status": "SEARCH_FAILED",
                "query": clean_query,
                "results": [],
                "relevant_count": 0,
                "irrelevant_count": 0,
                "avg_relevance": 0.0,
                "top_relevance": 0.0,
                "latency_ms": elapsed_ms,
                "searxng_total_ms": elapsed_ms,
                "searxng_fast_ms": elapsed_ms if is_fast else 0.0,
                "searxng_deep_ms": elapsed_ms if not is_fast else 0.0,
                "profile": profile,
                "engine_count_requested": len(selected_engines),
                "engines_requested": selected_engines,
                "engine_failures": 0,
                "engine_cooldowns": len(self.health_tracker.get_cooldown_engines()),
                "unresponsive_engines": [],
                "attempts": 1,
                "error": str(exc),
                "_telemetry_deltas": deltas
            }


searxng_provider = SearxNGProvider()