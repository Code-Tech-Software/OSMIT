import re
import requests

from django.conf import settings

class GitHubUpdateError(Exception):
    """Error durante la comunicación con GitHub"""
    pass


def Obtener_url_repositorio():
    """Obtiene la url base del repositoriode actuzalizaciones."""
    return f"https://api.github.com/repos/{settings.GITHUB_UPDATE_OWNER}/{settings.GITHUB_UPDATE_REPO}"

def Obtener_headers(descarga=False):
    """Genera las cabeceras necesarias para acceder a github."""
    return {
        "Authorization":f"Bearer {settings.GITHUB_UPDATE_TOKEN}",
        "Accept": (
            "application/octet-stream"
            if descarga else "application/vnd.github+json"
        ),
        "X-GitHub-Api-Version": "2022-11-28",
    }


def obtener_ultima_actualizacion():
    """Consulta las publicaciones  de GitHub y obtiene la actualizacion
    Con el amyor version code correspondientye al canal configurado.
    
    El canal testing utiliza publicaciones preliminares.
    El canal stable utiliza unicamente publicaciones estables.
    Ignora borradores y publicaciones sun un APK valido.
    """
    canal=settings.GITHUB_UPDATE_CHANNEL
    if canal not in ("testing","stable"):
        raise GitHubUpdateError(f"Canal de actualizaciones no válido: {canal}")

    url = f"{Obtener_url_repositorio()}/releases"
    actualizaciones = []
    parametros = {"per_page": 100}

    while url:
        try:
            response = requests.get(url, headers=Obtener_headers(), params=parametros, timeout =15)
            response.raise_for_status()
        except requests.RequestException as error:
            raise GitHubUpdateError(f"Error al consultar las actualizaciones: {error}") from error

        for release in response.json():
            if release.get("draft"):
                continue

            es_preliminar = release.get("prerelease", False)
            if canal == "stable" and es_preliminar:
                continue

            for asset in release.get("assets", []):
                nombre = asset.get("name", "")

                coincidencia = re.fullmatch(
                    r"osmit-(\d+(?:\.\d+)+)-(\d+)\.apk",
                    nombre
                )

                if not coincidencia:
                    continue

                if asset.get("state") != "uploaded":
                    continue

                actualizaciones.append({
                    "version_name": coincidencia.group(1),
                    "version_code": int(coincidencia.group(2)),
                    "nombre_archivo": nombre,
                    "asset_id": asset["id"],
                    "tamano":asset["size"],
                    "sha256": asset.get("digest"),
                    "fecha_publicacion": release.get("published_at"),
                    "descripcion": release.get("body") or "",
                    "canal":canal
                })
        url = response.links.get("next", {}).get("url")
        parametros = None
    if not actualizaciones:
        return None

    return max(actualizaciones, key=lambda x: x["version_code"])


def descargar_apk(asset_id):
    """
    Solicita a GitHub el archivo APK correspondiente a la ultima
    actualizacion autorizada para el canal configurado.

    Devuelve una respuesta en streaming para evitar cargar 
    todo el archivo en la memoria del servidor. 
    """
    actualizacion = obtener_ultima_actualizacion()
    if (not actualizacion) or (actualizacion["asset_id"] != asset_id):
        raise GitHubUpdateError("La actualizacion solicitada no está disponible.")

    url = f"{Obtener_url_repositorio()}/releases/assets/{asset_id}"
    try:
        response = requests.get(url, headers=Obtener_headers(descarga=True), allow_redirects=True, timeout=(10,60))
        response.raise_for_status()
    except requests.RequestException as error:
        raise GitHubUpdateError(f"Error al descargar el APK: {error}") from error

    if "application/json" in response.headers.get("Content-Type", ""):
        response.close()
        raise GitHubUpdateError("Git hub no devolvio el archivo APK solicitado")

    return response

