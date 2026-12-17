"""Validate and expand catalog readiness checks."""

import json
import re
from ipaddress import ip_address
from sys import float_info
from urllib.parse import urlsplit

from backend.config_fields import ID, check_keys, require


def validate_service_url(url, location):
    if re.search(r"[^\x21-\x7e]|[\\#]", url):
        raise location.error("service check URL contains an invalid character or fragment")
    try:
        parts = urlsplit(url)
        loopback = ip_address(parts.hostname or "").is_loopback
        port = parts.port
    except ValueError as error:
        raise location.error("service check URL must use a numeric loopback address and a valid port") from error
    if (parts.scheme != "http" or not loopback or port == 0
            or not re.fullmatch(r"(?:\[[0-9a-fA-F:.]+\]|[0-9.]+)(?::[0-9]+)?", parts.netloc)):
        raise location.error("service check URL must use HTTP and a numeric loopback address without credentials")


def resolve_services(bindings, entries):
    services = {}
    for name, service in entries.items():
        if not ID.fullmatch(name):
            raise service.error(f"invalid service name {name!r}")
        fields = bindings.resolve(service).members()
        check_keys(fields, {"check", "timeoutSeconds", "intervalSeconds"})
        check_location = require(fields, "check", service)
        check = check_location.members()
        check_keys(check, {"type", "url", "expect"})
        check_type = require(check, "type", check_location)
        if check_type.value != "httpJson":
            raise check_type.error("service check type must be 'httpJson'")
        url_location = require(check, "url", check_location)
        url = url_location.text()
        validate_service_url(url, url_location)
        expect = require(check, "expect", check_location)
        if not expect.members():
            raise expect.error("service check expect must contain at least one JSON property")
        try:
            json.dumps(expect.value, allow_nan=False)
        except ValueError as error:
            raise expect.error("service check expect must contain only finite JSON numbers") from error
        timings = {}
        for key in ("timeoutSeconds", "intervalSeconds"):
            timing = require(fields, key, service)
            seconds = timing.value
            if (type(seconds) is not float and type(seconds) is not int) or not 0 < seconds <= float_info.max:
                raise timing.error(f"{key} must be a finite positive number of seconds")
            timings[key] = seconds
        services[name] = {
            "name": name,
            "check": {"type": check_type.value, "url": url, "expect": expect.value},
            **timings,
        }
    return services
