"""Calibration guidée : les étapes, leurs mires, la mesure de la capture et le bilan. Aucune interface ici.

Principe (comme la calibration HDR) : une mire s'affiche en plein écran, les LED la reproduisent par la vraie
chaîne de capture, et on règle jusqu'à ce que les LED collent à l'écran. À la fin, une mesure automatique compare
ce que la capture lit à ce qui est affiché.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import layout
from .config import SIDES, Settings
from .i18n import decimal, later, tr

BLUE = (0, 90, 255)                       # couleur des LED d'un côté, à l'étape « nombre de LED »

SIDE_NAMES = {"top": later("Haut"), "right": later("Droite"), "bottom": later("Bas"), "left": later("Gauche")}


@dataclass(frozen=True)
class Control:
    """Un réglage proposé dans une étape.

    kind : "param" (réglage du mode Ambilight, `key`), "order" (ordre des couleurs), "corner", "direction"
           (départ et sens de la bande), "counts" (LED par côté), "brightness" (luminosité générale).
    """
    kind: str
    key: str = ""


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    text: str
    how: str                       # "capture" : Ambilight réel | "test" : test du contrôleur | "measure" | "summary"
    swatches: tuple = ()           # ((nom, (r, v, b)), ...) : défilent tous les `period` secondes
    period: float = 2.4
    fade: float = 0.3              # durée du fondu d'une mire à l'autre (0 = d'un coup)
    controls: tuple = ()
    test: str = ""                 # "solid" | "chase" | "range" quand how == "test"


STEPS: tuple[Step, ...] = (
    Step("colors", later("Ordre des couleurs"),
         later("Chaque couleur affichée à l'écran doit s'allumer à l'identique sur les LED. Si le rouge s'allume en vert "
         "(ou en bleu), change l'ordre jusqu'à ce que les quatre couleurs collent."),
         "test", test="solid", period=2.2,
         swatches=((later("Rouge"), (255, 0, 0)), (later("Vert"), (0, 255, 0)), (later("Bleu"), (0, 0, 255)), (later("Blanc"), (255, 255, 255))),
         controls=(Control("order"),)),
    Step("layout", later("Départ et sens de la bande"),
         later("Un point blanc parcourt la bande, la LED 1 reste rouge. Le point à l'écran suit le sens réglé : les deux "
         "doivent bouger ensemble. Sinon, indique où se trouve la LED rouge et dans quel sens la bande tourne."),
         "test", test="chase", controls=(Control("corner"), Control("direction"))),
    Step("count", later("Côtés et nombre de LED"),
         later("Chaque côté s'allume à tour de rôle en bleu. Le segment allumé doit couvrir tout le bord montré à l'écran, "
         "ni plus ni moins : corrige le nombre de LED du côté concerné."),
         "test", test="range", period=2.6, controls=(Control("counts"),)),
    Step("black", later("Noir"),
         later("Sur le noir, aucune LED ne doit rester allumée ; sur les gris sombres, elles doivent rester aussi faibles "
         "que l'écran. Monte « Noir en dessous de » jusqu'à ce que le noir soit vraiment noir. Si les gris sombres "
         "éclairent trop la pièce, monte « Scènes sombres » ; s'ils s'éteignent, baisse-le."),
         "capture", period=2.4,
         swatches=((later("Noir"), (0, 0, 0)), (later("Quasi noir (6)"), (6, 6, 6)), (later("Très sombre (12)"), (12, 12, 12)),
                   (later("Sombre (22)"), (22, 22, 22)), (later("Gris foncé (40)"), (40, 40, 40))),
         controls=(Control("param", "black_below"), Control("param", "dark"), Control("param", "steady"))),
    Step("white", later("Blanc et gris neutres"),
         later("Le blanc et les gris des LED doivent paraître aussi neutres que ceux de l'écran : ni jaune, ni bleu, ni rose. "
         "Baisse le canal en trop (blanc trop bleu : baisse le bleu ; trop jaune : baisse le rouge et le vert)."),
         "capture", period=2.6,
         swatches=((later("Blanc"), (255, 255, 255)), (later("Gris clair"), (200, 200, 200)), (later("Gris moyen"), (128, 128, 128))),
         controls=(Control("param", "wb_r"), Control("param", "wb_g"), Control("param", "wb_b"))),
    Step("colors2", later("Couleurs"),
         later("Compare l'intensité des couleurs : les LED ne doivent être ni délavées, ni criardes par rapport à l'écran. "
         "Monte la saturation si elles sont ternes, baisse-la si elles sont fluo. « Couleurs franches » évite qu'une "
         "zone mélange deux teintes en un brun."),
         "capture", period=2.2,
         swatches=((later("Rouge"), (255, 0, 0)), (later("Vert"), (0, 255, 0)), (later("Bleu"), (0, 0, 255)), (later("Jaune"), (255, 220, 0)),
                   (later("Cyan"), (0, 220, 255)), (later("Magenta"), (255, 0, 200)), (later("Orange"), (255, 128, 0)),
                   (later("Teint de peau"), (224, 172, 140)), (later("Rose pastel"), (240, 160, 190)), (later("Vert sapin"), (30, 110, 60)),
                   (later("Bleu nuit"), (20, 40, 110))),
         controls=(Control("param", "saturation"), Control("param", "vivid"))),
    Step("grays", later("Gris et luminosité"),
         later("Les marches de gris doivent monter régulièrement, chacune visiblement plus claire que la précédente. Si les "
         "gris moyens sont trop sombres, baisse « Scènes sombres » (étape Noir) ou le gamma. Règle la luminosité "
         "générale selon la pièce."),
         "capture", period=2.2,
         swatches=((later("Gris 10 %"), (26, 26, 26)), (later("Gris 25 %"), (64, 64, 64)), (later("Gris 50 %"), (128, 128, 128)),
                   (later("Gris 75 %"), (191, 191, 191)), (later("Blanc"), (255, 255, 255))),
         controls=(Control("param", "gamma"), Control("brightness"))),
    Step("speed", later("Vitesse de réaction"),
         later("L'écran alterne brusquement noir, blanc et couleur. Les LED doivent suivre sans traîner et sans trembler : "
         "baisse le lissage pour plus de réactivité, monte-le si ça scintille."),
         "capture", period=1.7, fade=0.0,
         swatches=((later("Noir"), (0, 0, 0)), (later("Blanc"), (255, 255, 255)), (later("Noir"), (0, 0, 0)), (later("Rouge vif"), (255, 0, 0))),
         controls=(Control("param", "smoothing"), Control("param", "reactivity"))),
    Step("measure", later("Mesure automatique"),
         later("L'application compare ce que la capture d'écran lit à ce qui est réellement affiché, et vérifie le contrôleur, "
         "le nombre de LED et la vitesse."),
         "measure"),
    Step("summary", later("Terminé"),
         later("Voici un dégradé de teintes sur tout l'écran : les LED du haut doivent le reproduire de gauche à droite. "
         "Si tout te va, garde les réglages ; sinon annule pour revenir exactement à avant."),
         "summary"),
)

STEP_BY_ID = {s.id: s for s in STEPS}


# ---------------------------------------------------------------------------- côtés de la bande
def side_ranges(settings: Settings) -> dict[str, tuple[int, int]]:
    """Pour chaque côté équipé : (numéro de la première LED à partir de 1, nombre de LED), dans l'ordre de la bande."""
    ranges: dict[str, list[int]] = {}
    for position, (side, _) in enumerate(layout.led_map(settings), start=1):
        ranges.setdefault(side, []).append(position)
    return {side: (min(numbers), len(numbers)) for side, numbers in ranges.items()}


def lit_sides(settings: Settings) -> list[str]:
    ranges = side_ranges(settings)
    return [side for side in SIDES if side in ranges]


# ---------------------------------------------------------------------------- mesure de la capture
MEASURE_SWATCHES = ((later("Blanc"), (255, 255, 255)), (later("Gris"), (128, 128, 128)), (later("Rouge"), (255, 0, 0)),
                    (later("Vert"), (0, 255, 0)), (later("Bleu"), (0, 0, 255)), (later("Noir"), (0, 0, 0)))
OK_ERROR = 10                      # écart (sur 255) en dessous duquel la capture est fidèle
WARN_ERROR = 24


@dataclass(frozen=True)
class Measure:
    name: str
    expected: tuple
    got: tuple
    error: int


@dataclass(frozen=True)
class Line:
    level: str                     # "ok" | "warn" | "bad" | "info"
    text: str


def strip_color(strip: np.ndarray) -> tuple[int, int, int]:
    """Couleur « typique » de toute la bande : médiane de chaque canal (insensible à quelques LED bizarres)."""
    values = np.median(np.asarray(strip, dtype=np.float32).reshape(-1, 3), axis=0)
    return tuple(int(round(v)) for v in values)


def measure(name: str, expected: tuple, strip: np.ndarray) -> Measure:
    got = strip_color(strip)
    return Measure(name, tuple(expected), got, max(abs(g - e) for g, e in zip(got, expected)))


def build_report(measures: list[Measure], capture_ms: float | None, target_fps: float, send_fps: float, connected: bool,
                 demo: bool, lamps: int, configured: int, firmware: str = "", problem: str = "") -> list[Line]:
    """Le bilan de la mesure automatique, du plus important au moins important."""
    lines: list[Line] = []
    if problem:
        lines.append(Line("bad", tr("Capture impossible : {}", problem)))
    elif measures:
        worst = max(measures, key=lambda m: m.error)
        if worst.error <= OK_ERROR:
            lines.append(Line("ok", tr("La capture reproduit fidèlement l'écran (écart maximal : {} sur 255).", worst.error)))
        else:
            level = "warn" if worst.error <= WARN_ERROR else "bad"
            advice = (tr("Vérifie le HDR de Windows, la veilleuse / le filtre de lumière bleue, un profil de couleurs, "
                      "et que l'écran capturé (page Matériel) est bien celui où s'affiche la mire."))
            lines.append(Line(level, tr("La capture ne lit pas la couleur affichée : {} donne {} au lieu de {}. {}", tr(worst.name), _rgb(worst.got), _rgb(worst.expected), advice)))
            for m in measures:
                if m.error > OK_ERROR and m is not worst:
                    lines.append(Line("info", tr("{} : lu {}, attendu {}.", tr(m.name), _rgb(m.got), _rgb(m.expected))))
    if capture_ms is not None and not problem:
        budget = 1000.0 / max(target_fps, 1.0)
        per_second = 1000.0 / max(capture_ms, 0.1)
        if capture_ms <= budget:
            lines.append(Line("ok", tr("Capture : {:.0f} ms par image (jusqu'à {:.0f} images/s).", capture_ms, per_second)))
        else:
            lines.append(Line("warn", tr("Capture : {:.0f} ms par image, plus lent que les {:.0f} images/s demandées (limite : {:.0f}/s). Baisse les images par seconde ou monte la « précision de capture » (page Matériel, mode expert).", capture_ms, target_fps, per_second)))
    if demo:
        lines.append(Line("info", tr("Mode démo : le contrôleur n'est pas testé.")))
    elif not connected:
        lines.append(Line("bad", tr("Contrôleur non connecté : ferme DX Light, vérifie le câble USB, puis recommence.")))
    else:
        detail = " " + tr("(micrologiciel {})", firmware) if firmware else ""
        lines.append(Line("ok", tr("Contrôleur connecté{}.", detail)))
        if lamps and lamps != configured:
            lines.append(Line("warn", tr("Le contrôleur annonce {} LED mais la bande est réglée sur {} : corrige le nombre de LED (page Matériel › Détecter et appliquer).", lamps, configured)))
        elif lamps:
            lines.append(Line("ok", tr("Nombre de LED réglé = nombre annoncé par le contrôleur ({}).", lamps)))
        if send_fps > 0:
            level = "ok" if send_fps >= 0.6 * target_fps else "warn"
            lines.append(Line(level, tr("Envoi aux LED : {:.0f} images/s.", send_fps)))
    return lines


def _rgb(color: tuple) -> str:
    return "({}, {}, {})".format(*color)


# ---------------------------------------------------------------------------- avant / après
SETTING_KEYS = ("leds_top", "leds_right", "leds_bottom", "leds_left", "side_order", "reverse_strip", "color_order")
SETTING_LABELS = {"leds_top": later("LED en haut"), "leds_right": later("LED à droite"), "leds_bottom": later("LED en bas"),
                  "leds_left": later("LED à gauche"), "side_order": later("Ordre des côtés"), "reverse_strip": later("Bande inversée"),
                  "color_order": later("Ordre des couleurs")}


def take_snapshot(settings: Settings, state) -> dict:
    """Tout ce que la calibration peut modifier, pour pouvoir annuler."""
    return {"settings": {k: getattr(settings, k) for k in SETTING_KEYS},
            "params": dict(state.modes["ambilight"]), "brightness": state.brightness,
            "mode": state.mode}


def changes(before: dict, settings: Settings, state, param_labels: dict[str, str]) -> list[tuple[str, str, str]]:
    """Les réglages modifiés depuis l'instantané : [(nom, avant, après)]."""
    out: list[tuple[str, str, str]] = []
    for key, old in before["settings"].items():
        new = getattr(settings, key)
        if new != old:
            out.append((tr(SETTING_LABELS[key]), fmt_value(old), fmt_value(new)))
    for key, old in before["params"].items():
        new = state.modes["ambilight"][key]
        if new != old and key in param_labels:
            out.append((tr(param_labels[key]), fmt_value(old), fmt_value(new)))
    if abs(state.brightness - before["brightness"]) > 1e-9:
        out.append((tr("Luminosité"), fmt_value(before["brightness"]), fmt_value(state.brightness)))
    return out


def fmt_value(value) -> str:
    if isinstance(value, bool):
        return tr("oui") if value else tr("non")
    if isinstance(value, float):
        return decimal(f"{value:.2f}")
    if isinstance(value, (tuple, list)):
        return " › ".join(str(v) for v in value)
    return str(value)
