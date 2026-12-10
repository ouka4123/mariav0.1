"""Reusable template tags and filters shared across the whole project.

Load in any template with ``{% load core_tags %}``.
"""
from django import template
from django.conf import settings

from apps.core.whatsapp import (
    GENERIC_MESSAGE,
    build_product_message,
    build_whatsapp_url,
)
from apps.core.translation import translate

register = template.Library()


from decimal import Decimal, InvalidOperation

@register.filter
def multiply(value, arg):
    """Multiply a value by an argument (e.g. unit price x quantity)."""
    if value is None or arg is None:
        return 0
    try:
        val_dec = Decimal(str(value))
        arg_dec = Decimal(str(arg))
        return val_dec * arg_dec
    except (InvalidOperation, ValueError, TypeError):
        return 0


@register.simple_tag(takes_context=True)
def active_nav(context, url_name):
    """Return the ``active`` class when the given URL name is the current page.

    Usage in templates::

        <li class="nav-item {% active_nav 'products:list' %}">...</li>
    """
    request = context.get("request")
    if request is None:
        return ""
    resolver = getattr(request, "resolver_match", None)
    if resolver is not None and resolver.url_name == url_name:
        return "active"
    return ""


@register.filter
def status_badge_class(status):
    """Map an order/status string to a Bootstrap badge colour class."""
    mapping = {
        "pending": "bg-warning text-dark",
        "processing": "bg-info text-dark",
        "delivered": "bg-success",
        "cancelled": "bg-danger",
        "shipped": "bg-primary",
    }
    return mapping.get(status, "bg-secondary")


@register.simple_tag(takes_context=True)
def whatsapp_href(context, product=None):
    """Return a ``wa.me`` click-to-chat URL, or ``""`` when unconfigured.

    The floating widget calls it with no argument for the generic greeting;
    the product detail button passes a product to prefill the enquiry. An
    empty result means the caller must render no anchor at all.
    """
    if product is None:
        message = GENERIC_MESSAGE
    else:
        request = context.get("request")
        if request is not None:
            absolute_url = request.build_absolute_uri(product.get_absolute_url())
        else:
            absolute_url = product.get_absolute_url()
        message = build_product_message(product, absolute_url)
    return build_whatsapp_url(settings.WHATSAPP_NUMBER, message)


@register.filter(name="tr")
def translate_filter(value):
    """Translate a visible template label into the active language."""
    return translate(value)


@register.simple_tag(name="tr")
def translate_tag(value):
    """Translate a literal label from a template."""
    return translate(value)
