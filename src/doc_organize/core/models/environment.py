"""Diagnóstico del entorno: GPU, audio/vídeo, Office y comprobaciones."""

from typing import Literal

from pydantic import BaseModel, Field


class GpuStatus(BaseModel):
    """Estado de soporte de GPU del entorno donde corre doc_organize (menú Escaneo de la web).

    Detección de entorno software, no de permisos por usuario/rol: el mismo
    resultado aplica a cualquier sesión, porque depende únicamente de qué hay
    instalado/disponible en el proceso servidor, no de quién pregunta.
    """

    gpu_support_installed: bool = Field(..., description="Si `torch` con CUDA (extra `ocr-gpu`) está instalado en este entorno")
    gpu_active: bool = Field(..., description="Si hay una GPU CUDA disponible y utilizable ahora mismo")
    instructions: str | None = Field(default=None, description="Instrucciones para activar la GPU, si `gpu_active` es `False`")


class AvStatus(BaseModel):
    """Estado de soporte de audio/vídeo del entorno donde corre el servidor (menú Escaneo).

    Mismo patrón que `GpuStatus`: detección de entorno software, sin permisos por
    usuario/rol. A diferencia de la GPU (cuya ausencia solo degrada a CPU), sin
    `asr_installed`/`ffmpeg_installed` la conversión de audio/vídeo falla siempre
    — por eso `ready` se usa también como pre-check bloqueante en el CLI
    (`_run_scan`), no solo como aviso informativo en una interfaz.
    """

    asr_installed: bool = Field(..., description="Si el backend de transcripción ASR (extra `av`, Whisper) está instalado")
    ffmpeg_installed: bool = Field(..., description="Si el binario `ffmpeg` está disponible en el PATH del sistema (necesario para vídeo)")
    ready: bool = Field(..., description="Si `asr_installed` y `ffmpeg_installed` son ambos `True`")
    instructions: str | None = Field(
        default=None, description="Qué falta instalar/configurar, específico a lo que falte; `None` si `ready` es `True`"
    )


EnvironmentCheckStatus = Literal["ok", "warning", "error"]


class EnvironmentCheck(BaseModel):
    """Una comprobación del entorno (`check_environment`, 2.0.0, F2).

    Attributes:
        name (str): Qué se comprueba (`python`, `docling`, `extra:site`, `ai:<nombre>`...).
        status (str): `ok`, `warning` (funciona con limitaciones) o `error` (algo no funcionará).
        detail (str): Qué se encontró (versiones, sin rutas ni claves).
        remedy (str | None): Qué hacer si no es `ok`.
        model (str | None): En las de IA (2.2.0), el modelo que se pidió (alias del proxy).
        served_model (str | None): En las de IA (2.2.0), el modelo que dice la respuesta que contestó, si lo dice
            (el que hay detrás del alias, según el proxy); `None` si no lo dice.
        dimension (int | None): En las de embeddings (2.2.0), la dimensión de los vectores.
    """

    name: str
    status: EnvironmentCheckStatus
    detail: str
    remedy: str | None = None
    model: str | None = None
    served_model: str | None = None
    dimension: int | None = None


class EnvironmentReport(BaseModel):
    """Resultado de `check_environment` (2.0.0, F2): una entrada por comprobación.

    Attributes:
        checks (list[EnvironmentCheck]): Comprobaciones en orden.
        checked_at (str): Cuándo se hizo (ISO 8601, UTC).
    """

    checks: list[EnvironmentCheck] = Field(default_factory=list)
    checked_at: str

    @property
    def ok(self) -> bool:
        """Sin errores (los avisos no cuentan)."""
        return all(check.status != "error" for check in self.checks)


class OfficeStatus(BaseModel):
    """Estado de soporte de LibreOffice del entorno donde corre el servidor (menú Escaneo).

    Mismo patron que `AvStatus`/`GpuStatus`: deteccion de entorno software, sin
    permisos por usuario/rol. Necesario porque Docling delega en `soffice`/
    `libreoffice` (via PATH) la conversion de Excel legado (`.xls`) a `.xlsx`
    antes de poder parsearlo -- a diferencia de audio/video, `.xls` no es
    opt-in (forma parte de `SUPPORTED_EXTENSIONS` siempre activo), asi que este
    estado no bloquea el escaneo entero: solo evita el viaje de ida y vuelta
    por Docling para un `.xls` concreto cuando ya se sabe que va a fallar (ver
    `converter.py::convert_document`).
    """

    libreoffice_installed: bool = Field(..., description="Si el binario `soffice`/`libreoffice` esta disponible en el PATH del sistema")
    instructions: str | None = Field(default=None, description="Instrucciones para instalar LibreOffice, si `libreoffice_installed` es `False`")
