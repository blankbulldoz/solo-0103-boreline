from .codec import make
from .topology import compose, inverse


def cascade(first, second, version):
    return make(compose(first.wiring, second.wiring), version)


def reverse(artifact, version):
    return make(inverse(artifact.wiring), version)


def recode(artifact, version):
    return make(artifact.wiring, version)
