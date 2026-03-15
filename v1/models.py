from pydantic import BaseModel, field_validator, model_validator
from typing import Literal, Optional
from datetime import date

class BaseRequest(BaseModel):
    effective_date: date
    user: str = "System"

# --- Payload Models (What goes inside the JSON) ---

class RelocationPayload(BaseModel):
    stop_code: str
    road_name: str
    direction: Literal['Downstream', 'Upstream']
    distance_m: float
    status: Literal['Permanent', 'Temporary']

    new_latitude: Optional[float] = None
    new_longitude: Optional[float] = None

    @field_validator('stop_code')
    def validate_code(cls, v):
        if not v.isdigit(): raise ValueError("Stop Code must be numeric")
        return v

class RemeasurePayload(BaseModel):
    start_node: str
    end_node: str
    distance_km: float
    reason: str

class NewLinkPayload(BaseModel):
    start_node: str
    end_node: str
    distance_km: float

class NewStopPayload(BaseModel):
    stop_code: str
    road_name: str
    latitude: float
    longitude: float
    description: str

    @field_validator('stop_code')
    def validate_code(cls, v):
        if not v.isdigit(): raise ValueError("Stop Code must be numeric")
        return v

# --- UI Models (For displaying tables) ---

class LinkView(BaseModel):
    link_id: str
    start_node: str
    end_node: str
    distance_km: float
    valid_from: Optional[object]

# --- Admin / Bulk Upload Models ---

class AdminStopUpload(BaseModel):
    stop_code: str
    road_name: str
    latitude: float
    longitude: float
    description: Optional[str] = None
    
    @field_validator('stop_code')
    def clean_code(cls, v):
        return str(v).strip()

class AdminLinkUpload(BaseModel):
    start_node: str
    end_node: str
    distance_km: float
    
    @field_validator('start_node', 'end_node')
    def clean_nodes(cls, v):
        return str(v).strip()