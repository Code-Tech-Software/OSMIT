

from pathlib import Path
import os
import dj_database_url
from dotenv import load_dotenv

load_dotenv()

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.1/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = 'django-insecure-0-cfnqbjt*egrx!&ky54^!d5e+3srlrbpv58^1#)-0o+3$7q4r'

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = False

ALLOWED_HOSTS = ['*']
CSRF_TRUSTED_ORIGINS = [
    "https://osmit.up.railway.app",
    "https://1a2b73bf2a61.ngrok-free.app"
]

# Application definition

INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.admin',  # APICACION DEL ADMIN
    'whitenoise.runserver_nostatic',
    'Usuario',  # APLICACION DE USUARIOS
    'ProductoTerminado',  # APLICACION
    'ProductoGranel',  # APLICACION
    'VehiculosRutas',  # APLICACION
    'appMovil',
    'VentasPWA',
    'rest_framework',
    'cloudinary',  # cloudinary
    'cloudinary_storage',  # cloudinary
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    "whitenoise.middleware.WhiteNoiseMiddleware",
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'OSMIT.middleware.RegistroActividadMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'OSMIT.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates',
                 # BASE_DIR / "VentasPWA" / "templates"
                 ]
        ,
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',

            ],
        },
    },
]

WSGI_APPLICATION = 'OSMIT.wsgi.application'

# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases

DATABASES = {
  'default': dj_database_url.config(default=os.getenv("DATABASE_URL"))
}
# DATABASES = {
#    'default': {
#        'ENGINE': 'django.db.backends.postgresql',
#        'NAME': 'Osmit_Pruebas',
#        'USER': 'postgres',
#        'PASSWORD': 'ADMIN',
#        'HOST': 'localhost',
#        'PORT': '5433',
#    }
# }


#DATABASES = {
#    'default': {
#        'ENGINE': 'django.db.backends.sqlite3',
#        'NAME': BASE_DIR / 'db.sqlite3',
#    }
#}

# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    # {
    #   'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    # },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 3,
        }
    },
    # {
    #    'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    # },
    # {
    #    'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    # },
]

LANGUAGE_CODE = 'es-mx'  # Español (México)

TIME_ZONE = 'America/Mexico_City'

USE_I18N = True  # Activar internacionalización
USE_L10N = True  # Activar localización
USE_TZ = True  # Activar soporte para zonas horarias

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# -----------------------COSAS NUEVAS  QUE MODIFIQUE-----------------------------------#
AUTH_USER_MODEL = 'Usuario.Usuario'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

MEDIA_URL = '/media/'  # URL base para los archivos multimedia

# MEDIA_ROOT = os.path.join(BASE_DIR, 'media')  # Ruta en el sistema de archivos donde se guardarán los archivos
# ---------


STATIC_URL = 'static/'

STATICFILES_DIRS = [
    BASE_DIR / "static",  # Esta línea le indica a Django que busque los archivos estáticos en la carpeta "static"
    # BASE_DIR / "VentasPWA" / "static",
]
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')  # recolecta todo lo estatic

STORAGES = {
    "default": {
        "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

CLOUDINARY_STORAGE = {
    'CLOUD_NAME': os.getenv('CLOUDINARY_CLOUD_NAME'),
    'API_KEY': os.getenv('CLOUDINARY_API_KEY'),
    'API_SECRET': os.getenv('CLOUDINARY_API_SECRET'),
}

PUSHER_APP_ID = os.getenv('PUSHER_APP_ID')
PUSHER_KEY = os.getenv('PUSHER_KEY')
PUSHER_SECRET = os.getenv('PUSHER_SECRET')
PUSHER_CLUSTER = os.getenv('PUSHER_CLUSTER')
OSMIT_ADMIN_PIN_HASH = os.getenv("OSMIT_ADMIN_PIN_HASH", "")

# ==========================================================
# ACTUALIZACIONES DE LA APLICACIÓN ANDROID
# ==========================================================

GITHUB_UPDATE_TOKEN = os.getenv("GITHUB_UPDATE_TOKEN", "")
GITHUB_UPDATE_OWNER = os.getenv("GITHUB_UPDATE_OWNER", "")
GITHUB_UPDATE_REPO = os.getenv("GITHUB_UPDATE_REPO", "")
GITHUB_UPDATE_CHANNEL = os.getenv("GITHUB_UPDATE_CHANNEL", "stable")


# ==========================================================
# SISTEMA DE LOGS OSMIT
# ==========================================================

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,

    "formatters": {
        "osmit": {
            "format": "[{asctime}] [{levelname}] [{name}] {message}",
            "style": "{",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
    },

    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "osmit",
            "stream": "ext://sys.stdout",
        },
    },

    "loggers": {
        "osmit": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}