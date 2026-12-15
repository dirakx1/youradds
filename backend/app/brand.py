"""'Mi marca': the brand bible a user fills in once. Creatives, video, copy, the Copilot and the WhatsApp agent
read it instead of asking for product / audience / tone / language again."""
import json
import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from . import ai
from .auth import current_user
from .db import session_scope
from .models import Brand

router = APIRouter(prefix="/api/brand", dependencies=[Depends(current_user)])

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
JSON_FIELDS = ("palette", "products", "reviews")
TEXT_FIELDS = ("name", "story", "tone", "language", "currency", "fonts", "ideal_customer", "objections", "limits",
               "website", "whatsapp")

# The guided interview, every step optional. (field, Spanish question, Spanish hint, English question, English hint,
# Spanish "why we ask", English "why we ask"). The frontend walks these in order and picks the language of the page.
INTERVIEW = [
    ("name", "¿Cómo se llama tu negocio o marca?", "Ej.: Café La Montaña",
     "What is your business or brand called?", "E.g.: Mountain Coffee",
     "Para firmar tus anuncios y textos con tu nombre real.", "So your ads and copy carry your real name."),
    ("story", "Cuéntame su historia en pocas líneas: ¿quién la creó, por qué y qué la hace distinta?", "",
     "Tell me its story in a few lines: who started it, why, and what makes it different?", "",
     "Para que los textos suenen a tu negocio y no a un anuncio genérico.", "So the copy sounds like your business, not a generic ad."),
    ("ideal_customer", "¿Quién es tu cliente ideal? Edad, dónde vive, qué le importa.", "Ej.: Mujeres de 25 a 45 en Medellín que quieren café de origen.",
     "Who is your ideal customer? Age, where they live, what they care about.", "E.g.: Women 25 to 45 in Medellín who want single-origin coffee.",
     "Para dirigir los anuncios a la gente correcta y hablarle con sus palabras.", "To aim the ads at the right people and speak their language."),
    ("tone", "¿Cómo le hablas a tus clientes?", "Ej.: cercano, divertido, profesional, elegante.",
     "How do you talk to your customers?", "E.g.: friendly, fun, professional, elegant.",
     "Para escribir con el mismo tono con el que ya los atiendes.", "To write in the same voice you already use with them."),
    ("products", "¿Qué vendes? Escribe un producto por línea con precio: nombre | descripción corta | precio", "Ej.: Café 500 g | Grano de origen, tostión media | $38.000",
     "What do you sell? One product per line with its price: name | short description | price", "E.g.: Coffee 500 g | Single-origin beans, medium roast | $38,000",
     "Para que cada anuncio promocione un producto real con su precio y no tengas que escribirlo cada vez.", "So each ad promotes a real product with its price, without retyping it every time."),
    ("objections", "¿Qué dudas o excusas ponen tus clientes para no comprar?", "Ej.: “Es caro”, “no sé si llega a mi ciudad”.",
     "What doubts or excuses do customers give for not buying?", "E.g.: “It's expensive”, “I don't know if it ships to my city”.",
     "Para que los anuncios y las respuestas de WhatsApp resuelvan esas dudas de frente.", "So ads and WhatsApp replies answer those doubts head on."),
    ("reviews", "¿Qué reseñas reales te han dejado? Una por línea: nombre: comentario. Solo reales, nunca inventadas.", "Puedes dejarlo vacío.",
     "What real reviews have you received? One per line: name: comment. Real ones only, never invented.", "You can leave it empty.",
     "Para usar opiniones verdaderas como prueba social. Nunca inventamos reseñas.", "To use true opinions as social proof. We never invent reviews."),
    ("limits", "¿Qué nunca debemos decir o mostrar en tus anuncios?", "Ej.: no prometer resultados médicos, no hablar de la competencia.",
     "What must we never say or show in your ads?", "E.g.: no medical claims, never mention competitors.",
     "Para evitar promesas o temas que te pongan en problemas.", "To avoid promises or topics that could get you in trouble."),
    ("website", "¿Cuál es la página web o tienda en línea de tu negocio?", "Ej.: mitienda.co o https://instagram.com/mitienda. Puedes dejarlo vacío.",
     "What is your business website or online shop?", "E.g.: myshop.co or https://instagram.com/myshop. You can leave it empty.",
     "Para que el botón de tus anuncios lleve a tus clientes a un lugar.", "So your ad button sends customers somewhere."),
    ("whatsapp", "¿Cuál es tu número de WhatsApp para atender a tus clientes?", "Ej.: 300 123 4567. Los botones de tus anuncios abrirán este chat si no hay página web.",
     "What is your WhatsApp number for customers?", "E.g.: 300 123 4567. Your ad buttons open this chat if there is no website.",
     "Para que los clientes te escriban directo desde el anuncio.", "So customers can message you straight from the ad."),
    ("palette", "¿Cuáles son los colores de tu marca? Elige hasta tres con la paleta.", "",
     "What are your brand colors? Pick up to three with the palette.", "",
     "Para que las imágenes y videos salgan con los colores de tu marca.", "So images and videos come out in your brand colors."),
]


def normalize_link(raw: str) -> str:
    """A web address or a WhatsApp number -> a clickable https URL ('' when empty)."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"[\s().+-]", "", raw)
    if digits.isdigit() and 7 <= len(digits) <= 15:
        if len(digits) == 10 and digits.startswith("3"):      # Colombian mobile without the country code
            digits = "57" + digits
        return "https://wa.me/" + digits
    if not re.match(r"^https?://", raw, re.I):
        raw = "https://" + raw
    if not re.match(r"^https?://[^\s/]+\.[^\s/]+", raw, re.I):
        raise HTTPException(400, "The button link must be a web address or a WhatsApp number")
    return raw


def button_link(b: Optional[dict]) -> str:
    """Where an ad button goes by default: the brand's website, else its WhatsApp chat."""
    if not b:
        return ""
    return normalize_link(b.get("website", "")) or normalize_link(b.get("whatsapp", ""))


class Product(BaseModel):
    name: str = Field(max_length=80)
    description: str = Field("", max_length=500)
    price: str = Field("", max_length=20)


class Review(BaseModel):
    name: str = Field(max_length=40)
    text: str = Field(max_length=140)


class BrandIn(BaseModel):
    name: str = Field("", max_length=80)
    story: str = Field("", max_length=1500)
    tone: str = Field("", max_length=60)
    language: str = Field("es", max_length=5)
    currency: str = Field("COP", max_length=3)
    palette: list[str] = Field(default_factory=list, max_length=3)
    fonts: str = Field("", max_length=80)
    ideal_customer: str = Field("", max_length=500)
    objections: str = Field("", max_length=800)
    limits: str = Field("", max_length=800)
    website: str = Field("", max_length=300)
    whatsapp: str = Field("", max_length=30)
    products: list[Product] = Field(default_factory=list, max_length=10)
    reviews: list[Review] = Field(default_factory=list, max_length=10)

    @field_validator("website")
    @classmethod
    def _site(cls, v):
        try:
            normalize_link(v)
        except HTTPException:
            raise ValueError("website must be a web address")
        return v

    @field_validator("whatsapp")
    @classmethod
    def _wa(cls, v):
        d = re.sub(r"[\s().+-]", "", v or "")
        if d and not (d.isdigit() and 7 <= len(d) <= 15):
            raise ValueError("WhatsApp must be a phone number")
        return v

    @field_validator("palette")
    @classmethod
    def _hex(cls, v):
        if any(not HEX.match(c) for c in v):
            raise ValueError("colors must look like #RRGGBB")
        return [c.lower() for c in v]


def _row_dict(row: Brand) -> dict:
    out = {k: getattr(row, k) or "" for k in TEXT_FIELDS}
    for k in JSON_FIELDS:
        try:
            out[k] = json.loads(getattr(row, k) or "[]")
        except ValueError:
            out[k] = []
    out["completed"] = bool(row.completed_at)
    return out


def get(user_id: int) -> Optional[dict]:
    with session_scope() as session:
        row = session.get(Brand, user_id)
        return _row_dict(row) if row else None


def is_complete(b: dict) -> bool:
    """Minimum the generators need: a name, one product and a customer description."""
    return bool(b["name"].strip() and any(p["name"].strip() for p in b["products"]) and b["ideal_customer"].strip())


@router.get("")
def read(user: dict = Depends(current_user)):
    return {"brand": get(user["id"]), "interview": [{"field": f, "question": q, "hint": h, "question_en": qe, "hint_en": he, "why": w, "why_en": we}
                                              for f, q, h, qe, he, w, we in INTERVIEW]}


@router.put("")
def save(body: BrandIn, user: dict = Depends(current_user)):
    data = body.model_dump()
    products = [p for p in data["products"] if p["name"].strip()]
    reviews = [r for r in data["reviews"] if r["name"].strip() and r["text"].strip()]
    data["products"], data["reviews"] = products, reviews
    complete = is_complete(data)
    values = {k: data[k].strip() for k in TEXT_FIELDS}
    values.update({k: json.dumps(data[k], ensure_ascii=False) for k in JSON_FIELDS})
    with session_scope() as session:
        existing = session.get(Brand, user["id"])
        done = existing.completed_at if existing and existing.completed_at else None
        values["completed_at"] = (done or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")) if complete else None
        stmt = insert(Brand).values(user_id=user["id"], **values)
        session.execute(stmt.on_conflict_do_update(index_elements=[Brand.user_id],
                                                  set_={**values, "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")}))
    return get(user["id"])


class RefineIn(BaseModel):
    story: str = Field("", max_length=1500)
    tone: str = Field("", max_length=60)


@router.post("/refine")
def refine(body: RefineIn, user: dict = Depends(current_user)):
    """Optional: tighten the story the owner typed. Uses only what they wrote; without an LLM it returns it unchanged."""
    story = body.story.strip()
    if not story or not ai.llm_available():
        return {"story": story, "llm": False}
    try:
        out = ai._ask("You edit a small business's brand story in Spanish. Keep every fact exactly; add none. "
                      "Reply with ONLY the improved text, max 600 characters.", f"Tone: {body.tone or 'cercano'}\n\n{story}", 400)
        return {"story": out.strip()[:600], "llm": True}
    except Exception:
        return {"story": story, "llm": False}


# ---- how the rest of the app uses the brand -------------------------------------------------------------

def theme_for(b: dict) -> Optional[str]:
    """Encoded theme string ('brand:#aaaaaa,#bbbbbb,#cccccc') understood by render.resolve_theme, or None."""
    return "brand:" + ",".join(b["palette"]) if b and b["palette"] else None


def fill(user_id: int, body, *, kind: str) -> Optional[dict]:
    """Fill the fields the request left empty from the brand (explicit values always win), validate what's still
    required, and return the brand (or None when the account has none yet). Mutates ``body`` in place so a stored
    request (video jobs) replays with the same values."""
    b = get(user_id)
    if b is None or not b["completed"]:
        if not getattr(body, "product", "").strip():
            raise HTTPException(400, "Create your brand first (Mi marca) or enter a product")
        b = b if b and b["completed"] else None
    if b:
        product = next((p for p in b["products"] if p["name"] == body.product), None)
        if not body.product.strip():
            product = b["products"][0]
            body.product = product["name"]
        if product:
            if hasattr(body, "description") and not body.description:
                body.description = product["description"]
            if hasattr(body, "price") and not body.price:
                body.price = product["price"]
        for attr in ("link", "landing_url"):                  # the button / page defaults to the brand's own
            if hasattr(body, attr) and not getattr(body, attr):
                setattr(body, attr, button_link(b))
        if hasattr(body, "audience") and not body.audience:
            body.audience = b["ideal_customer"][:120]
        if hasattr(body, "tone") and not body.tone:
            body.tone = b["tone"] or "friendly"
        if not body.language:
            body.language = b["language"]
        if hasattr(body, "theme") and not body.theme:
            body.theme = theme_for(b) or "purple"
        if hasattr(body, "testimonials") and not body.testimonials and kind == "creative":
            body.testimonials = b["reviews"][:3]     # the owner's own real reviews, never generated ones
    if not body.language:
        body.language = "es"
    if hasattr(body, "theme") and not body.theme:
        body.theme = "purple"
    return b


def prompt_block(b: Optional[dict]) -> str:
    """Brand facts and limits for LLM prompts. Only what the owner wrote."""
    if not b:
        return ""
    lines = [f"Brand: {b['name']}"]
    for label, key in (("Story", "story"), ("Tone of voice", "tone"), ("Ideal customer", "ideal_customer"),
                       ("Common objections", "objections")):
        if b.get(key):
            lines.append(f"{label}: {b[key]}")
    if b.get("limits"):
        lines.append(f"NEVER say or show (hard rule): {b['limits']}")
    return "\n".join(lines)
