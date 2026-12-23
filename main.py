
import os
import hmac
import shutil
import tempfile
import asyncio
import subprocess

from pathlib import Path

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    Header,
    HTTPException
)

from fastapi.responses import FileResponse
from starlette.background import BackgroundTask


# =====================================================
# PETES DWG TO DXF
# API PRINCIPAL
# =====================================================

app = FastAPI(
    title="PETES DWG TO DXF",
    description="Conversor DWG a DXF mediante GNU LibreDWG",
    version="1.0.1"
)


# =====================================================
# CONFIGURACION
# =====================================================

API_KEY = os.getenv("API_KEY", "").strip()

MAX_FILE_SIZE = 30 * 1024 * 1024

CONVERSION_TIMEOUT = 120

DXF_VERSION = "r2018"

CHUNK_SIZE = 1024 * 1024


# =====================================================
# VALIDAR API KEY
# =====================================================

def validar_api_key(x_api_key):

    if not API_KEY:

        raise HTTPException(
            status_code=503,
            detail="API KEY no configurada en el servidor."
        )

    if not hmac.compare_digest(
        API_KEY,
        x_api_key or ""
    ):

        raise HTTPException(
            status_code=401,
            detail="API KEY incorrecta."
        )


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

@app.get("/")
def inicio():

    return {
        "aplicacion": "PETES DWG TO DXF",
        "estado": "ACTIVO",
        "version": "1.0.1",
        "motor": "GNU LibreDWG"
    }


# =====================================================
# ESTADO DEL SERVIDOR
# =====================================================

@app.get("/health")
def health():

    motor = shutil.which("dwg2dxf")

    return {
        "estado": "OK" if motor else "ERROR",
        "motor_libredwg": bool(motor),
        "api_configurada": bool(API_KEY),
        "version_salida": DXF_VERSION
    }


# =====================================================
# CONVERSION DWG A DXF
# =====================================================

@app.post("/convert")
async def convertir_dwg(

    file: UploadFile = File(...),

    x_api_key: str = Header(default="")

):

    # ---------------------------------------------
    # VALIDAR ACCESO
    # ---------------------------------------------

    validar_api_key(x_api_key)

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

    except Exception:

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
