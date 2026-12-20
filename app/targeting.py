from ipaddress import ip_address

ALLOWED_DEVICES = {"mobile", "desktop", "tablet"}
ALLOWED_OS = {"android", "ios", "windows", "macos", "linux", "other"}


def split_allow(value: str | None) -> set[str]:
    if not value:
        return set()
    parts = {part.strip().lower() for part in value.replace(";", ",").split(",")}
    parts.discard("")
    if "all" in parts or "*" in parts:
        return set()
    return parts


def client_country(headers: dict[str, str], ip: str | None) -> str | None:
    for key in ("cf-ipcountry", "x-country", "x-appengine-country"):
        raw = headers.get(key)
        if raw and raw.strip() and raw.strip().upper() not in {"XX", "T1"}:
            return raw.strip().upper()
    if ip and _is_local(ip):
        return "LOCAL"
    return None


def _is_local(ip: str) -> bool:
    try:
        addr = ip_address(ip)
    except ValueError:
        return ip in {"localhost", "127.0.0.1", "::1"}
    return addr.is_loopback or addr.is_private


def parse_agent(user_agent: str | None) -> tuple[str, str]:
    ua = (user_agent or "").lower()
    if "ipad" in ua or "tablet" in ua:
        device = "tablet"
    elif "mobi" in ua or "android" in ua or "iphone" in ua:
        device = "mobile"
    else:
        device = "desktop"
    if "android" in ua:
        os_name = "android"
    elif "iphone" in ua or "ipad" in ua or "ios" in ua:
        os_name = "ios"
    elif "windows" in ua:
        os_name = "windows"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "macos"
    elif "linux" in ua:
        os_name = "linux"
    else:
        os_name = "other"
    return device, os_name


def click_source(query: dict[str, str]) -> str | None:
    for key in ("src", "source", "utm_source"):
        value = (query.get(key) or "").strip().lower()
        if value:
            return value[:80]
    return None


def targeting_error(
    *,
    geo: str | None,
    devices: str | None,
    os_allow: str | None,
    sources: str | None,
    country: str | None,
    device: str,
    os_name: str,
    source: str | None,
) -> str | None:
    allowed_geo = split_allow(geo)
    if allowed_geo:
        if country == "LOCAL":
            pass
        elif not country or country.lower() not in allowed_geo:
            return "Click blocked by geo targeting"
    allowed_devices = split_allow(devices)
    if allowed_devices and device not in allowed_devices:
        return "Click blocked by device targeting"
    allowed_os = split_allow(os_allow)
    if allowed_os and os_name not in allowed_os:
        return "Click blocked by OS targeting"
    allowed_sources = split_allow(sources)
    if allowed_sources and (not source or source not in allowed_sources):
        return "Click blocked by traffic-source targeting"
    return None
