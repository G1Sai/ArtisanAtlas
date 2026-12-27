"""Parse an externally managed PostgreSQL URI without logging its contents."""

from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured


def postgres_from_url(value, *, debug=False, staging=False):
    try:
        url = urlsplit(value)
        if (
            url.scheme not in {"postgresql", "postgres"}
            or not url.hostname
            or not url.username
            or not url.password
            or not url.path.startswith("/")
            or len(url.path) <= 1
            or url.fragment
        ):
            raise ValueError
        if staging and not url.hostname.endswith(".neon.tech"):
            raise ValueError
        query = parse_qs(url.query, strict_parsing=True)
        if set(query) - {"sslmode", "channel_binding"} or any(len(v) != 1 for v in query.values()):
            raise ValueError
        sslmode = query.get("sslmode", ["require"])[0]
        if sslmode not in {"require", "verify-ca", "verify-full"} and not (
            debug and sslmode in {"disable", "allow", "prefer"}
        ):
            raise ValueError
        options = {"sslmode": sslmode}
        if "channel_binding" in query:
            binding = query["channel_binding"][0]
            if binding not in {"require", "prefer"} and not (debug and binding == "disable"):
                raise ValueError
            options["channel_binding"] = binding
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(url.path[1:]),
            "USER": unquote(url.username),
            "PASSWORD": unquote(url.password),
            "HOST": url.hostname,
            "PORT": str(url.port or 5432),
            "OPTIONS": options,
        }
    except (TypeError, ValueError):
        raise ImproperlyConfigured("Invalid or insecure PostgreSQL DATABASE_URL") from None
