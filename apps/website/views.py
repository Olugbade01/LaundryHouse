"""Public pages. Everything shown comes from the owner's website details and the live price list."""

from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.text import slugify

from apps.catalog.models import ItemType, Price, Service

from .models import SiteProfile

# ---------------------------------------------------------------------------
# Static content for each service tab.
# Keyed by the slug of the service name (slugify(service.name)).
# The owner controls names, is_active and display_order in the catalogue.
# ---------------------------------------------------------------------------
SERVICE_CONTENT = {
    "ironing-only": {
        "photo": "img/photos/ready_suits.jpg",
        "photo_alt": "Pressed shirts and trousers on hangers",
        "intro": "Ironing Only is for the clothes you have already washed but never get round to pressing.",
        "description": (
            "Bring them in as they are, and we will press every piece until it is smooth, sharp "
            "and ready to wear. Shirts, trousers, dresses and everything in between are handled "
            "with care. Walk out the door looking as crisp as you feel."
        ),
        "highlights": [
            "No need to wash first — bring them as they are",
            "Every piece pressed smooth and sharp",
            "Shirts, trousers, dresses and more",
            "Per item — bring as many as you like",
        ],
    },
    "dry-cleaning": {
        "photo": "img/photos/ready_suits.jpg",
        "photo_alt": "Dry-cleaned suits pressed and ready",
        "intro": "Dry Cleaning is for the pieces that deserve a little extra attention.",
        "description": (
            "Tailored jackets, formal wear and delicate garments are checked at drop-off, "
            "cleaned with care and returned looking sharp. Every item is confirmed in your "
            "presence, so you know exactly what you handed over and what you are collecting. "
            "Your best clothes, treated the way they should be."
        ),
        "highlights": [
            "Every item confirmed at drop-off and collection",
            "Tailored jackets, formal wear and delicates",
            "Returned looking sharp",
            "Per-item pricing — no surprises",
        ],
    },
    "stain-removal": {
        "photo": "img/photos/collected_clothes.jpg",
        "photo_alt": "Garment after stain removal treatment",
        "intro": "Stain Removal is for the marks you thought were there to stay.",
        "description": (
            "Tell us what happened and where, and we will give the stain the focused attention "
            "it needs before the item is cleaned. We handle each fabric with care and are honest "
            "about what can be achieved. Spills happen. They don't have to be permanent."
        ),
        "highlights": [
            "Tell us what the stain is for the best result",
            "Focused treatment before the full wash",
            "Honest about what can be achieved",
            "Every fabric handled with appropriate care",
        ],
    },
    "bedding-duvets": {
        "photo": "img/photos/white_duvet.jpg",
        "photo_alt": "Clean white duvet",
        "video": "video/clean_towels.mp4",
        "intro": "Bedding & Duvets is for the bulky items your home machine simply cannot handle.",
        "description": (
            "Duvets, pillows, bedsheets, and bulky items that won't fit in a home machine. "
            "We wash them thoroughly and return them fresh, hygienic, and properly dried — "
            "no damp smell, no clumping."
        ),
        "highlights": [
            "Handles bulky items home machines can't",
            "Thoroughly washed and fully dried",
            "Hygienic and fresh-smelling",
            "Per-item pricing",
        ],
    },
    "curtains": {
        "photo": "img/photos/spread_duvet.jpg",
        "photo_alt": "Freshly cleaned curtains and bedding laid out",
        "video": "video/clean_towels.mp4",
        "intro": "Curtains is for the one task everyone puts off.",
        "description": (
            "We clean your curtains carefully and return them fresh, bringing the colour and "
            "brightness back to your rooms. No ladders, no heavy lifting, and no wrestling with "
            "fabric that is bigger than your washing machine."
        ),
        "highlights": [
            "No ladders or heavy lifting needed",
            "Colour and brightness restored",
            "Handled carefully to protect the fabric",
            "Returned fresh and ready to rehang",
        ],
    },
    "uniforms": {
        "photo": "img/photos/collected_clothes.jpg",
        "photo_alt": "Clean, pressed uniforms ready to wear",
        "intro": "Uniforms is for schools, offices and organisations that need a consistent, well-presented look.",
        "description": (
            "We wash and press staff uniforms, school wear and workwear, returning each item "
            "clean, crisp and ready to wear. Bring them in as a bundle — every piece is counted "
            "and confirmed with you."
        ),
        "highlights": [
            "Schools, offices and organisations welcome",
            "Every piece counted and confirmed at drop-off",
            "Returned clean, crisp and ready to wear",
            "Per-item pricing",
        ],
    },
    "bulk-commercial": {
        "photo": "img/photos/washing_machines.jpg",
        "photo_alt": "Industrial washing machines for large volumes",
        "video": "video/washing_machine.mp4",
        "intro": "Bulk & Commercial is built for hotels, clinics, schools, offices and organisations with laundry that never stops.",
        "description": (
            "We handle large volumes with the same care as a single bag. Every load is recorded "
            "when it arrives and when it is collected, and customers can view their order history "
            "whenever they need it, so your records are always clear. "
            "Reliable laundry, reliable records, and one less thing to manage."
        ),
        "highlights": [
            "Hotels, clinics, schools, offices and organisations",
            "Every load recorded at arrival and collection",
            "Full order history available online",
            "Same care regardless of volume",
        ],
    },
    "special-care-items": {
        "photo": "img/photos/ready_suits.jpg",
        "photo_alt": "Delicate garments handled with care",
        "intro": "Special Care Items is for the clothes that mean the most.",
        "description": (
            "Suits, wedding dresses, delicate fabrics and adire need more than an ordinary wash. "
            "We take the time to handle them properly, confirming every piece in your presence "
            "when you bring it in and when you collect it. "
            "Some garments are worth that extra care. We are here to give it."
        ),
        "highlights": [
            "Every piece confirmed with you at drop-off and collection",
            "Suits, wedding dresses, adire and delicate fabrics",
            "Handled with methods suited to the fabric",
            "No item leaves without your sign-off",
        ],
    },
    "wash-and-fold": {
        "photo": "img/photos/spread_duvet.jpg",
        "photo_alt": "Freshly washed and folded laundry",
        "video": "video/clean_towels.mp4",
        "intro": "Wash and Fold is our everyday service: bring the bag, we do the rest.",
        "description": (
            "Your clothes are washed separately from every other customer's, dried, folded "
            "neatly and returned ready to put away. Per-item pricing means you always know "
            "what you are paying for."
        ),
        "highlights": [
            "Never mixed with another customer's items",
            "Washed with products suited to the fabric",
            "Dried and folded neatly, ready to put away",
            "Per-item pricing, no surprises",
        ],
    },
    "express-service": {
        "photo": "img/photos/collected_clothes.jpg",
        "photo_alt": "Clothes ready for quick collection",
        "video": "video/front_page_washing_machine.mp4",
        "intro": "Express Service is for the days when you simply need it sooner.",
        "description": (
            "Depending on the volume, your laundry can be ready in as little as 30 minutes. "
            "Tell us when you need it, and we will tell you honestly what is possible."
        ),
        "highlights": [
            "Ready in as little as 30 minutes",
            "Honest about what is achievable",
            "Same quality, faster turnaround",
            "Numbered receipt for every payment",
        ],
    },
    # Laundry Services — overview page
    "laundry-services": {
        "photo": "img/photos/collected_clothes.jpg",
        "photo_alt": "Freshly washed and folded clothes",
        "video": "video/front_page_washing_machine.mp4",
        "intro": (
            "Laundry takes time that most of us would rather spend elsewhere. "
            "At Adewumi LaundryHouse, we take it off your hands and give it the care it deserves."
        ),
        "description": (
            "From a single bag of everyday clothes to the bedding for a whole hotel, every order is "
            "handled the same way: checked in with you, washed with the right products, never mixed "
            "with another customer's items, and returned so clean, so crisp."
        ),
        "services_list": (
            "Whatever you need, we have a service for it: Ironing Only, Dry Cleaning, "
            "Stain Removal, Bedding & Duvets, Curtains, Uniforms, Bulk & Commercial, "
            "Special Care Items and Express Service."
        ),
        "highlights": [
            "Every item checked in with you at drop-off",
            "Never mixed with another customer's items",
            "Washed with the right products for each fabric",
            "Returned clean, crisp, and receipted",
        ],
        "how_it_works": [
            {"num": "1", "title": "Hand it over",
             "body": ("Bring your laundry to us in GRA, Ilorin, or let us come to you with our pickup service. "
                      "Either way, every item is counted and confirmed in your presence.")},
            {"num": "2", "title": "We take care of it",
             "body": ("Your laundry is washed, pressed or cleaned by our experienced team, "
                      "using modern machines and appropriate soap.")},
            {"num": "3", "title": "Get it back",
             "body": "Collect it from us when it is ready, and we will check every item with you again before you leave."},
            {"num": "4", "title": "Keep your records",
             "body": ("Order as a guest, or create a free account and see your orders, payments "
                      "and collections whenever you like. The choice is yours.")},
        ],
        "closing": "Whether you come to us or we come to you, bring us your laundry. We'll bring it back so clean, so crisp.",
    },
}


def _active_services():
    """Active services in display order. Each gets a .slug and .tab_icon attribute."""
    TAB_ICONS = {
        "ironing-only":       "iron",
        "dry-cleaning":       "sparkles",
        "stain-removal":      "drop",
        "bedding-and-duvets": "layers",
        "curtains":           "wind",
        "uniforms":           "hanger",
        "bulk-and-commercial":"layers",
        "special-care-items": "star",
        "express-service":    "zap",
        "laundry-services":   "shirt",
    }
    services = list(Service.objects.filter(is_active=True).order_by("display_order", "name"))
    for s in services:
        s.slug = slugify(s.name)
        s.tab_icon = TAB_ICONS.get(s.slug, "shirt")
    return services


def _prices_for(service):
    """Active prices for one service, in item-type name order."""
    return (Price.objects.available()
            .filter(service=service)
            .select_related("item_type")
            .order_by("item_type__name"))


def _is_partial(request):
    """True when the JS tab-switcher is asking for just the content fragment."""
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def _full_price_list():
    """Every offered pair, item type first, for the public full price list."""
    return (Price.objects.available()
            .select_related("item_type", "service")
            .order_by("item_type__name", "service__name"))


def home(request):
    return render(request, "website/home.html", {"services": _active_services()})


def prices(request):
    """
    /services-and-pricing/  — redirects to the first active service tab.
    /services-and-pricing/<slug>/  — full page (or content fragment for XHR).
    """
    profile = SiteProfile.load()
    if not profile.show_prices:
        raise Http404

    services = _active_services()
    if not services:
        # No active services at all — show the page shell with an empty state.
        return render(request, "website/prices.html", {"services": [], "selected": None,
                                                        "content": {}, "prices": [],
                                                        "all_prices": []})
    # Redirect bare /services-and-pricing/ to the first tab.
    return redirect("service_detail", slug=services[0].slug)


def service_detail(request, slug):
    """
    Full page or XHR content fragment for one service tab.
    Hidden (404) when show_prices is off.
    """
    if not SiteProfile.load().show_prices:
        raise Http404

    services = _active_services()

    # Find the matching service.
    selected = None
    for s in services:
        if s.slug == slug:
            selected = s
            break
    if selected is None:
        raise Http404

    prices_qs = list(_prices_for(selected))
    content = SERVICE_CONTENT.get(slug, {})
    all_prices = list(_full_price_list())

    if _is_partial(request):
        # Return only the swappable content panel — no page chrome.
        return render(request, "website/prices_panel.html", {
            "selected": selected,
            "content": content,
            "prices": prices_qs,
        })

    return render(request, "website/prices.html", {
        "services": services,
        "selected": selected,
        "content": content,
        "prices": prices_qs,
        "all_prices": all_prices,
    })


def contact(request):
    return render(request, "website/contact.html")


def about(request):
    services = Service.objects.filter(is_active=True).order_by("display_order", "name")
    return render(request, "website/about.html", {"services": services})


def privacy(request):
    return render(request, "website/privacy.html")


def terms(request):
    return render(request, "website/terms.html")
