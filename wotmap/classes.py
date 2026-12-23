"""Klasy pojazdów w WoT i ich nazwy w UI."""

# Kolejność = indeks w tablicach heatmap. Nie zmieniaj bez przebudowy danych.
CLASSES = ("lightTank", "mediumTank", "heavyTank", "AT-SPG", "SPG")
LT, MT, HT, TD, SPG = range(len(CLASSES))

SHORT = {LT: "LT", MT: "MT", HT: "HT", TD: "TD", SPG: "SPG"}
LABELS = {
    LT: "Lekki (LT)",
    MT: "Średni (MT)",
    HT: "Ciężki (HT)",
    TD: "Niszczyciel czołgów (TD)",
    SPG: "Artyleria (SPG)",
}


def class_from_tags(tags: str) -> int | None:
    """Z pola <tags> z list.xml (np. 'mediumTank premium') wyciąga indeks klasy."""
    words = set(tags.split())
    for idx, name in enumerate(CLASSES):
        if name in words:
            return idx
    return None


def class_from_short(value: str) -> int | None:
    value = value.strip().upper()
    for idx, short in SHORT.items():
        if short == value:
            return idx
    return None
