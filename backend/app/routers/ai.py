import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.schemas import AiForecast, CurrentUser
from app.services.ai_service import AiInvalidAnswer, AiNoData, AiService, AiTimeout

log = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])


def require_ai_key():
    if not settings.gemini_api_key:
        raise HTTPException(status_code=503, detail="KI nicht eingerichtet")


@router.get("/analyse")
def analyse(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """KI-Frühwarnung zu den Ausgaben der letzten 3 Monate (Machbarkeitstest)."""
    require_ai_key()
    try:
        answer = AiService(db).analyse(user.id)
    except AiTimeout:
        raise HTTPException(status_code=504, detail="KI antwortet nicht rechtzeitig")
    except Exception:
        log.exception("KI-Analyse fehlgeschlagen")
        raise HTTPException(status_code=502, detail="KI-Dienst nicht erreichbar")
    return {"answer": answer}


@router.get("/forecast", response_model=AiForecast)
def forecast(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """KI-Schätzung des Kontostands am Ende der nächsten 3 Monate, mit Bericht und Warnungen.

    Ergänzt nur die normale Prognose (/forecast/), die davon unberührt bleibt.
    """
    require_ai_key()
    try:
        return AiService(db).forecast(user.id)
    except AiNoData:
        raise HTTPException(status_code=422, detail="Noch keine Buchungen für eine KI-Schätzung")
    except AiTimeout:
        raise HTTPException(status_code=504, detail="KI antwortet nicht rechtzeitig")
    except AiInvalidAnswer as e:
        log.warning("KI-Prognose: ungültige Antwort (%s)", e)
        raise HTTPException(status_code=502, detail="KI-Antwort ungültig")
    except Exception:
        log.exception("KI-Prognose fehlgeschlagen")
        raise HTTPException(status_code=502, detail="KI-Dienst nicht erreichbar")
