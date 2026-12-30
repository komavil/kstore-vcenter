"""Disque des pools ajouté au déploiement d'un kstore : unité SCSI libre (OVA 1.7.x à un disque, 1.8.0 à deux)."""
from kvcp.deploy import unite_libre


def test_ova_un_disque():
    assert unite_libre([0]) == 1


def test_ova_systeme_immuable_deux_disques():
    assert unite_libre([0, 1]) == 2


def test_unite_7_reservee():
    assert unite_libre([0, 1, 2, 3, 4, 5, 6]) == 8
