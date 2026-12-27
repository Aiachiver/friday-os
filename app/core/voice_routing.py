"""Voice cloud consent lasts only for the explicitly enabled session."""

import re


def route_spoken_text(text: str, *, session_cloud: bool, explicit_cloud_enabled: bool) -> tuple[str, bool]:
    text = text.strip()
    private = re.match(r"^(?:friday[, ]+)?(?:private|privately)[: ,]+(.+)$", text, re.I)
    if private:
        return private.group(1).strip(), False
    cloud = re.match(r"^(?:friday[, ]+)?ask ai[: ,]+(.+)$", text, re.I)
    if cloud and (session_cloud or explicit_cloud_enabled):
        return cloud.group(1).strip(), True
    return text, session_cloud
