"""Ordered derivation: any-length routes, kept stations and their witnesses.

A route is a list of verified artifacts whose legs are traversed in delivery
order.  Station numbers in this module are always 1-based, exactly as they are
typed into a request, so line one of a route is station 1.

The composed wiring follows each leg from input to output, so a later leg sees
the output coordinates of the legs before it.  The witness kept for a station
is the wiring carried over from the route's start through that station, which
is exactly what a station-by-station run held in hand after that leg; it is
recomposed and re-read on its own, and its parents stay in delivery order.
"""

from .codec import make
from .faults import Refusal
from .limits import MAX_ROUTE
from .topology import compose, inverse


def _checked_stations(route, keep):
    if not 1 <= len(route) <= MAX_ROUTE:
        raise Refusal("route_count", "请提供 1 至 256 段的串接路线。")
    if keep is None:
        keep = []
    if not isinstance(keep, list):
        raise Refusal("keep_shape", "点名要留的站请写为站号数组。")
    stations = []
    for station in keep:
        if type(station) is not int or not 1 <= station <= len(route):
            raise Refusal("keep_range", "点名站号超出本路线范围。")
        if station in stations:
            raise Refusal("keep_repeat", "同一站号不可重复点名。")
        stations.append(station)
    return sorted(stations)


def cascade_route(route, keep, version):
    """Compose an ordered route and witness every named station.

    Stations are numbered from 1 in delivery order.  Every leg is already
    verified by the caller, and only fully composed results are encoded, so a
    refusal can never publish a partial route as the delivered artifact or as
    a kept station.
    """
    stations = set(_checked_stations(route, keep))
    total = None
    parents = []
    witnesses = []
    for index, artifact in enumerate(route, 1):
        total = artifact.wiring if total is None else compose(total, artifact.wiring)
        parents.append(artifact.receipt)
        if index in stations:
            result = make(total, version)
            witnesses.append({"station": index, "artifact": result.summary(),
                              "wire": result.raw, "parents": list(parents)})
    product = make(total, version)
    return product, witnesses


def cascade(first, second, version):
    return cascade_route([first, second], [], version)[0]


def reverse(artifact, version):
    return make(inverse(artifact.wiring), version)


def recode(artifact, version):
    return make(artifact.wiring, version)
