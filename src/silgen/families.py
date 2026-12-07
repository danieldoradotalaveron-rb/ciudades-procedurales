"""Building recipes per architectural family, the heroes each can carry, and whether it is on the project theme.

On theme = a semi-destroyed, melancholic city. Off-theme families (science fiction, alien, organic, floating...) are
kept only as stress tests and are reported apart by the bench.
"""
from __future__ import annotations

FAMILIES: dict[str, dict] = {
    'ruined_europe': {"types": ['ruin', 'gothic', 'tower', 'ruin', 'chimney'], "heroes": ['tower'], "on_theme": True},
    'brutalist': {"types": ['brutalist', 'brutalist', 'tower', 'monolith'], "heroes": ['monolith', 'arcology'], "on_theme": True},
    'gothic': {"types": ['gothic', 'gothic', 'ruin', 'tower', 'church'], "heroes": ['cathedral'], "on_theme": True},
    'industrial': {"types": ['industrial', 'chimney', 'tank', 'sawtooth', 'crane'], "heroes": ['refinery'], "on_theme": True},
    'asian_futurist': {"types": ['pagoda', 'tower', 'tower', 'antenna', 'stack'], "heroes": ['pagoda'], "on_theme": True},
    'coastal': {"types": ['house', 'dome', 'tower', 'lighthouse', 'ruin'], "heroes": ['lighthouse', 'viaduct'], "on_theme": True},
    'cliff': {"types": ['terrace', 'house', 'stack', 'brutalist'], "heroes": ['terrace'], "on_theme": True},
    'ancient': {"types": ['citadel', 'terrace', 'dome', 'house', 'spire'], "heroes": ['citadel', 'terrace'], "on_theme": True},
    'port': {"types": ['crane', 'industrial', 'sawtooth', 'chimney', 'tower'], "heroes": ['crane', 'ship'], "on_theme": True},
    'highway': {"types": ['tower', 'brutalist', 'stack', 'industrial'], "heroes": ['viaduct', 'bridge'], "on_theme": True},
    'vertical_slums': {"types": ['stack', 'stack', 'house', 'antenna'], "heroes": ['stack'], "on_theme": True},
    'science_fiction': {"types": ['dome', 'spire', 'monolith', 'tower', 'antenna'], "heroes": ['orbital', 'dome'], "on_theme": False},
    'alien': {"types": ['crystal', 'spire', 'monolith', 'crystal'], "heroes": ['crystal', 'spire'], "on_theme": False},
    'electrical': {"types": ['antenna', 'pylon', 'industrial', 'tower', 'stack'], "heroes": ['antenna', 'pylon'], "on_theme": True},
    'cavern': {"types": ['gothic', 'tower', 'spire', 'stack', 'dome'], "heroes": ['cavegate'], "on_theme": False},
    'volcanic': {"types": ['citadel', 'gothic', 'spire', 'ruin'], "heroes": ['citadel'], "on_theme": True},
    'amusement': {"types": ['tower', 'ruin', 'house', 'stack'], "heroes": ['wheel'], "on_theme": True},
    'retrofuturist': {"types": ['dome', 'tower', 'antenna', 'spire', 'saucer'], "heroes": ['orbital'], "on_theme": False},
    'modular': {"types": ['stack', 'stack', 'brutalist', 'sawtooth'], "heroes": ['stack'], "on_theme": True},
    'floating': {"types": ['dome', 'spire', 'terrace', 'tower'], "heroes": ['floating'], "on_theme": False},
    'organic': {"types": ['mushroom', 'organic', 'spire', 'mushroom'], "heroes": ['mushroom'], "on_theme": False},
    'rural': {"types": ['house', 'windmill', 'church', 'house'], "heroes": ['windmill'], "on_theme": True},
    'surveillance': {"types": ['brutalist', 'watchtower', 'tower', 'antenna'], "heroes": ['watchtower'], "on_theme": True},
    'ice': {"types": ['dome', 'monolith', 'industrial', 'spire'], "heroes": ['dome'], "on_theme": True},
    'collapsed_city': {"types": ['collapsed', 'ruin', 'rubble', 'brutalist', 'tower', 'chimney'],
                       "heroes": ['collapsed', 'tower', 'cathedral'], "on_theme": True},
    'barricaded_district': {"types": ['house', 'brutalist', 'ruin', 'barricade', 'stack', 'gothic'],
                            "heroes": ['cathedral', 'tower'], "on_theme": True},
    'fallen_bridges': {"types": ['house', 'ruin', 'crane', 'tower', 'rubble'], "heroes": ['fallen_bridge'],
                       "on_theme": True},
    'crowd_square': {"types": ['gothic', 'house', 'brutalist', 'ruin', 'church'], "heroes": ['cathedral', 'dome'],
                     "on_theme": True},
    'smoke_city': {"types": ['industrial', 'chimney', 'ruin', 'tower', 'collapsed'], "heroes": ['refinery', 'tower'],
                   "on_theme": True},
}

# Events of the v1 pack, and the ones added by the extension (progressive collapse, smoke columns, crowds).
EVENTS_V1 = ['smoke_rise', 'drone_swarm', 'moon_rise', 'flood_rise', 'dust_storm', 'searchlights']
EVENTS_NEW = ['smoke_columns', 'crowd_march', 'collapse']


def on_theme(family: str) -> bool:
    return FAMILIES[family]["on_theme"]


# Nominal ground line (world y of the horizon in the elevation view); rugged grounds use their mean.
_HORIZON = {'coastal': 826.5, 'port': 826.5, 'fallen_bridges': 826.5, 'floating': 850.0, 'cavern': 886.0,
            'ice': 803.0, 'cliff': 780.0, 'ancient': 780.0, 'volcanic': 780.0}


def horizon_world_y(family: str) -> float:
    return _HORIZON.get(family, 808.0)
