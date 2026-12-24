"""
Base Django settings for OpenMobility OS.

City-agnostic. Multi-tenant via path-based URLs. Self-hostable.
See CLAUDE.md in the repo root for project principles.
"""

from pathlib import Path

import environ

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_DIR.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    DEPLOYMENT_MODE=(str, "public-demo"),
    DEFAULT_WORKSPACE_SLUG=(str, ""),
    DEFAULT_LOCALE=(str, "de"),
    MAP_TILE_URL=(str, "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
    MAP_TILE_ATTRIBUTION=(str, "© OpenStreetMap contributors"),
    # How the light basemap is drawn: "raster" (MAP_TILE_URL) or "vector" (the
    # MapLibre style at MAP_VECTOR_STYLE_URL_LIGHT).
    MAP_LIGHT_STYLE=(str, "raster"),
    MAP_VECTOR_STYLE_URL_LIGHT=(str, "https://tiles.openfreemap.org/styles/positron"),
    # How the dark basemap is drawn: "vector" (the MapLibre style at
    # MAP_VECTOR_STYLE_URL_DARK), "filter" (the MAP_TILE_URL tiles darkened in
    # the browser) or "raster" (MAP_TILE_URL_DARK). Unset means "raster" when
    # MAP_TILE_URL_DARK is set and "vector" otherwise. OpenFreeMap needs no API
    # key and can be self-hosted; if its style can't be loaded, the map falls
    # back to the filter.
    MAP_DARK_STYLE=(str, ""),
    MAP_VECTOR_STYLE_URL_DARK=(str, "https://tiles.openfreemap.org/styles/dark"),
    MAP_TILE_URL_DARK=(str, ""),
    MAP_TILE_ATTRIBUTION_DARK=(str, ""),
    # Optional satellite/aerial basemap. Defaults to Esri's keyless World
    # Imagery service so the satellite view works out of the box, but it is
    # overridable like any other tile source — self-hosters can point it at
    # their own WMTS/XYZ aerial layer, and clearing it simply hides the
    # satellite option (the open OSM light/dark basemaps remain the default).
    MAP_TILE_URL_SATELLITE=(
        str,
        "https://server.arcgisonline.com/ArcGIS/rest/services/"
        "World_Imagery/MapServer/tile/{z}/{y}/{x}",
    ),
    MAP_TILE_ATTRIBUTION_SATELLITE=(
        str,
        "Imagery © Esri, Maxar, Earthstar Geographics",
    ),
    OSM_OVERPASS_API=(str, "https://overpass-api.de/api/interpreter"),
    OSM_NOMINATIM_API=(str, "https://nominatim.openstreetmap.org/search"),
    AUTO_SEED_DEMO=(bool, True),
    PROJECT_REPO_URL=(str, "https://github.com/richardkfm/openmobility-os"),
)

env_file = REPO_ROOT / ".env"
if env_file.exists():
    env.read_env(str(env_file))

# --- Platform metadata ---
try:
    PLATFORM_VERSION = (REPO_ROOT / "VERSION").read_text().strip()
except OSError:
    PLATFORM_VERSION = "0.0.0"

PROJECT_REPO_URL = env("PROJECT_REPO_URL").rstrip("/")
PROJECT_RELEASE_URL = f"{PROJECT_REPO_URL}/releases/tag/v{PLATFORM_VERSION}"

# --- Security ---
SECRET_KEY = env("SECRET_KEY", default="dev-insecure-key-do-not-use-in-prod")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# --- Deployment / tenancy ---
DEPLOYMENT_MODE = env("DEPLOYMENT_MODE")
DEFAULT_WORKSPACE_SLUG = env("DEFAULT_WORKSPACE_SLUG")
ADMIN_TOKEN = env("ADMIN_TOKEN", default="")

# --- Map config ---
MAP_TILE_URL = env("MAP_TILE_URL")
MAP_TILE_ATTRIBUTION = env("MAP_TILE_ATTRIBUTION")
MAP_LIGHT_STYLE = env("MAP_LIGHT_STYLE")
MAP_VECTOR_STYLE_URL_LIGHT = env("MAP_VECTOR_STYLE_URL_LIGHT")
MAP_DARK_STYLE = env("MAP_DARK_STYLE")
MAP_VECTOR_STYLE_URL_DARK = env("MAP_VECTOR_STYLE_URL_DARK")
MAP_TILE_URL_DARK = env("MAP_TILE_URL_DARK")
MAP_TILE_ATTRIBUTION_DARK = env("MAP_TILE_ATTRIBUTION_DARK")
MAP_TILE_URL_SATELLITE = env("MAP_TILE_URL_SATELLITE")
MAP_TILE_ATTRIBUTION_SATELLITE = env("MAP_TILE_ATTRIBUTION_SATELLITE")
OSM_OVERPASS_API = env("OSM_OVERPASS_API")
OSM_NOMINATIM_API = env("OSM_NOMINATIM_API")
MOBILITHEK_CATALOG_URL = env(
    "MOBILITHEK_CATALOG_URL",
    default="https://mobilithek.info/mdp-api/files/catalogue/DCAT-AP.rdf",
)

AUTO_SEED_DEMO = env("AUTO_SEED_DEMO")

# --- Applications ---
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.gis",
    "rest_framework",
    "rest_framework_gis",
    "django_htmx",
    # OpenMobility OS apps
    "core",
    "workspaces",
    "goals",
    "datasets",
    "connectors",
    "measures",
    "maps",
    "api",
]

MIDDLEWARE = [
    # Compress responses. The map API returns large GeoJSON payloads — the
    # parked-car layer alone can reach several megabytes of highly repetitive
    # JSON for a city-sized workspace, which gzip takes down to a few percent of
    # that. Must stay first: Django requires it ahead of any middleware that
    # reads or writes the response body.
    #
    # Compressing a response that mixes a secret with attacker-controlled input
    # is the BREACH attack. Django mitigates it by randomising the CSRF token on
    # every request, which is why this is the standard Django arrangement. It
    # leaves WhiteNoise below alone: this middleware skips any response that
    # already carries a Content-Encoding, which is what WhiteNoise sets when it
    # serves a pre-compressed static file.
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "core.middleware.AdminTokenMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BACKEND_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
                "core.context_processors.platform_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database (PostGIS) ---
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgis://openmobility:changeme@db:5432/openmobility",
    )
}
DATABASES["default"]["ENGINE"] = "django.contrib.gis.db.backends.postgis"

# --- Passwords ---
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Internationalization ---
LANGUAGE_CODE = env("DEFAULT_LOCALE")
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ("de", "Deutsch"),
    ("en", "English"),
]

LOCALE_PATHS = [BACKEND_DIR / "locale"]

# --- Static / media ---
STATIC_URL = "static/"
STATIC_ROOT = REPO_ROOT / "staticfiles"
STATICFILES_DIRS = [BACKEND_DIR / "static"]

MEDIA_URL = "media/"
MEDIA_ROOT = REPO_ROOT / "mediafiles"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

# --- Cache ---
# Map responses reach tens of megabytes and are cached per query string. The
# default in-memory cache would hold up to 300 of them uncompressed in *each*
# worker, which any visitor can fill by varying the URL. Files are compressed,
# shared between workers and bounded.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": env("CACHE_DIR", default=str(REPO_ROOT / ".cache" / "omos")),
        "OPTIONS": {"MAX_ENTRIES": 200},
    }
}

# --- DRF ---
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Testing ---
# Discovery starts at the working directory, and `backend/` is not a package,
# so a bare `python manage.py test` from the repo root found zero tests and
# exited 0 — CI included. This runner points discovery at BACKEND_DIR when no
# test labels are given. See core/test_runner.py.
TEST_RUNNER = "core.test_runner.BackendDiscoverRunner"

# GDAL — auto-detect path for common Linux library locations

GDAL_LIBRARY_PATH = env("GDAL_LIBRARY_PATH", default=None)
if not GDAL_LIBRARY_PATH:
    for _candidate in [
        "/usr/lib/x86_64-linux-gnu/libgdal.so",
        "/usr/lib/libgdal.so",
    ]:
        from pathlib import Path as _P
        if _P(_candidate).exists():
            GDAL_LIBRARY_PATH = _candidate
            break

# --- Logging ---
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "[{levelname}] {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}
