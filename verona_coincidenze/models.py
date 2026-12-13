"""Modelli dati tipizzati per treni e coincidenze."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class TrainRecord:
    """Rappresenta un treno regionale in arrivo o partenza."""

    data: str
    direzione: str
    tipo: str
    numero_treno: int
    categoria: str
    origine_destinazione: str
    orario_programmato: str
    ritardo_min: int
    orario_effettivo: str
    binario_programmato: Optional[str]
    binario_effettivo: Optional[str]


@dataclass(frozen=True)
class ConnectionRecord:
    """Rappresenta una coincidenza calcolata tra arrivo e prima partenza utile."""

    data: str
    direzione: str
    treno_arrivo: int
    categoria_arrivo: str
    orario_arrivo_prog: str
    ritardo_arrivo_min: int
    orario_arrivo_eff: str
    binario_arrivo_eff: Optional[str]
    treno_partenza: int
    categoria_partenza: str
    orario_partenza_prog: str
    ritardo_partenza_min: int
    orario_partenza_eff: str
    binario_partenza_eff: Optional[str]
    margine_reale_min: int
    persa: bool
    distanza_binari: Optional[int]
