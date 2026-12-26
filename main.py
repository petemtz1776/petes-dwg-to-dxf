
import os
import hmac
import shutil
import tempfile
import asyncio
import subprocess
import json
import urllib.request
import urllib.error

from pathlib import Path
from typing import Optional

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    HTTPException,
    Depends
)

from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials
)

from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.background import BackgroundTask


# =====================================================
# PETES DWG TO DXF
# API PRINCIPAL
# =====================================================

app = FastAPI(
    title="PETES DWG TO DXF",
    description="Conversor DWG a DXF mediante GNU LibreDWG",
    version="1.0.2"
)


# =====================================================
# CORS — PERMITIR CONEXION DESDE PETES DFX TO KML/KMZ
# =====================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"]
)


# =====================================================
# SEGURIDAD SWAGGER
# =====================================================

security = HTTPBearer(auto_error=False)


# =====================================================
# CONFIGURACION
# =====================================================

AUTH_URL = os.getenv("AUTH_URL", "").strip()

MAX_FILE_SIZE = 30 * 1024 * 1024

CONVERSION_TIMEOUT = 120

DXF_VERSION = "r2018"

CHUNK_SIZE = 1024 * 1024


# =====================================================
# MODELO LOGIN
# =====================================================

class LoginRequest(BaseModel):
    user: str
    password: str


# =====================================================
# COMUNICACION CON GOOGLE APPS SCRIPT
# =====================================================

def llamar_apps_script(datos):

    if not AUTH_URL:
        raise HTTPException(
            status_code=503,
            detail="URL de autenticación no configurada."
        )

    try:

        contenido = json.dumps(datos).encode("utf-8")

        solicitud = urllib.request.Request(
            AUTH_URL,
            data=contenido,
            headers={
                "Content-Type": "application/json"
            },
            method="POST"
        )

        with urllib.request.urlopen(
            solicitud,
            timeout=30
        ) as respuesta:

            resultado = json.loads(
                respuesta.read().decode("utf-8")
            )

        return resultado

    except HTTPException:
        raise

    except Exception as error:

        print("ERROR APPS SCRIPT:", str(error))

        raise HTTPException(
            status_code=502,
            detail="No fue posible comunicarse con el servidor de autenticación."
        )


# =====================================================
# VALIDAR TOKEN DE SESION
# =====================================================

def validar_token(token):

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Debes iniciar sesión."
        )

    resultado = llamar_apps_script({
        "action": "check",
        "token": token
    })

    if not resultado.get("loggedIn"):

        raise HTTPException(
            status_code=401,
            detail="Sesión vencida o inválida. Inicia sesión nuevamente."
        )

    return resultado.get("username")


# =====================================================
# VERIFICAR MOTOR LIBREDWG
# =====================================================

def obtener_motor():

    motor = shutil.which("dwg2dxf")

    if not motor:

        raise HTTPException(
            status_code=503,
            detail="No se encontró el motor LibreDWG."
        )

    return motor


# =====================================================
# PAGINA PRINCIPAL
# =====================================================

@app.get("/", response_class=HTMLResponse)
def inicio():

    archivo_html = Path(__file__).parent / "static" / "index.html"

    if not archivo_html.is_file():
        raise HTTPException(
            status_code=404,
            detail="No se encontró static/index.html"
        )

    return HTMLResponse(
        content=archivo_html.read_text(encoding="utf-8")
    )


# =====================================================
# ESTADO DEL SERVIDOR
# =====================================================

@app.get("/health")
def health():

    motor = shutil.which("dwg2dxf")

    return {
        "estado": "OK" if motor else "ERROR",
        "motor_libredwg": bool(motor),
        "autenticacion_configurada": bool(AUTH_URL),
        "version_salida": DXF_VERSION
    }


# =====================================================
# INICIAR SESION
# =====================================================

@app.post("/login")
def login(datos: LoginRequest):

    user = datos.user.strip()
    password = datos.password

    if not user or not password:

        raise HTTPException(
            status_code=400,
            detail="INGRESA USUARIO Y PASSWORD"
        )

    resultado = llamar_apps_script({
        "action": "login",
        "user": user,
        "pass": password
    })

    if not resultado.get("ok"):

        raise HTTPException(
            status_code=401,
            detail=resultado.get(
                "error",
                "USUARIO O PASSWORD INCORRECTOS"
            )
        )

    if not resultado.get("token"):

        raise HTTPException(
            status_code=502,
            detail="Apps Script no devolvió un token de sesión."
        )

    return {
        "ok": True,
        "username": resultado.get("username"),
        "token": resultado.get("token")
    }


# =====================================================
# COMPROBAR SESION
# =====================================================

@app.get("/session")
async def session(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
):

    if not credentials:

        raise HTTPException(
            status_code=401,
            detail="Token de sesión no proporcionado."
        )

    token = credentials.credentials

    username = await asyncio.to_thread(
        validar_token,
        token
    )

    return {
        "loggedIn": True,
        "username": username
    }


# =====================================================
# CERRAR SESION
# =====================================================

@app.post("/logout")
def logout(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
):

    if not credentials:

        raise HTTPException(
            status_code=401,
            detail="Token de sesión no proporcionado."
        )

    token = credentials.credentials

    resultado = llamar_apps_script({
        "action": "logout",
        "token": token
    })

    return {
        "ok": bool(resultado.get("ok"))
    }


# =====================================================
# CONVERSION DWG A DXF
# =====================================================

@app.post("/convert")
async def convertir_dwg(

    file: UploadFile = File(...),

    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)

):

    # ---------------------------------------------
    # VALIDAR SESION
    # ---------------------------------------------

    if not credentials:

        raise HTTPException(
            status_code=401,
            detail="Debes iniciar sesión para convertir archivos."
        )

    token = credentials.credentials

    await asyncio.to_thread(
        validar_token,
        token
    )

    # ---------------------------------------------
    # VALIDAR NOMBRE
    # ---------------------------------------------

    if not file.filename:

        raise HTTPException(
            status_code=400,
            detail="No se recibió el nombre del archivo."
        )

    nombre = Path(file.filename).name

    if Path(nombre).suffix.lower() != ".dwg":

        raise HTTPException(
            status_code=400,
            detail="El archivo debe tener extensión DWG."
        )

    # ---------------------------------------------
    # VERIFICAR MOTOR
    # ---------------------------------------------

    motor = obtener_motor()

    # ---------------------------------------------
    # CREAR DIRECTORIO TEMPORAL
    # ---------------------------------------------

    carpeta = tempfile.mkdtemp(
        prefix="petes_dwg_"
    )

    entrada = os.path.join(
        carpeta,
        "entrada.dwg"
    )

    salida = os.path.join(
        carpeta,
        "resultado.dxf"
    )

    try:

        # -----------------------------------------
        # GUARDAR DWG POR BLOQUES
        # -----------------------------------------

        total = 0

        with open(entrada, "wb") as destino:

            while True:

                bloque = await file.read(CHUNK_SIZE)

                if not bloque:
                    break

                total += len(bloque)

                if total > MAX_FILE_SIZE:

                    raise HTTPException(
                        status_code=413,
                        detail="El archivo supera el límite de 30 MB."
                    )

                destino.write(bloque)

        if total == 0:

            raise HTTPException(
                status_code=400,
                detail="El archivo DWG está vacío."
            )

        # -----------------------------------------
        # EJECUTAR LIBREDWG
        # -----------------------------------------

        comando = [

            motor,

            "--as",
            DXF_VERSION,

            "-y",

            "-o",
            salida,

            entrada

        ]

        resultado = await asyncio.to_thread(

            subprocess.run,

            comando,

            capture_output=True,

            text=True,

            timeout=CONVERSION_TIMEOUT,

            check=False

        )

        # -----------------------------------------
        # VERIFICAR RESULTADO
        # -----------------------------------------

        if resultado.returncode != 0:

            detalle = (
                resultado.stderr or
                resultado.stdout or
                "Error desconocido de LibreDWG."
            )

            raise HTTPException(
                status_code=422,
                detail=detalle[-1500:]
            )

        if not os.path.isfile(salida):

            raise HTTPException(
                status_code=422,
                detail="LibreDWG no generó el archivo DXF."
            )

        if os.path.getsize(salida) == 0:

            raise HTTPException(
                status_code=422,
                detail="El archivo DXF generado está vacío."
            )

        # -----------------------------------------
        # PREPARAR DESCARGA
        # -----------------------------------------

        nombre_salida = (
            Path(nombre).stem + ".dxf"
        )

        return FileResponse(

            path=salida,

            filename=nombre_salida,

            media_type="application/dxf",

            background=BackgroundTask(

                shutil.rmtree,

                carpeta,

                ignore_errors=True

            )

        )

    # ---------------------------------------------
    # MANEJO DE ERRORES
    # ---------------------------------------------

    except HTTPException:

        shutil.rmtree(
            carpeta,
            ignore_errors=True
        )

        raise

    except subprocess.TimeoutExpired:

        shutil.rmtree(
            carpeta,
            ignore_errors=True
        )

        raise HTTPException(
            status_code=408,
            detail="La conversión superó los 120 segundos."
        )

    except Exception as error:

        print("ERROR CONVERSION:", str(error))

        shutil.rmtree(
            carpeta,
            ignore_errors=True
        )

        raise HTTPException(
            status_code=500,
            detail="Error interno durante la conversión."
        )

    finally:

        await file.close()
