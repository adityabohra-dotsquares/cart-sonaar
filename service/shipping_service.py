# service/shipping_service.py
from decimal import Decimal
from models.cart import Cart
from utils.shipping_client import calculate_cart_shipping


class ShippingService:
    def __init__(self, db):
        self.db = db

    async def recalculate_cart_shipping(self, cart: Cart, postcode: str | None):
        # persist postcode

        if postcode:
            cart.postcode = postcode

        if not postcode or not cart.items:
            self._reset_shipping(cart)
            return

        active_items = [i for i in cart.items if getattr(i, "is_active", True)]

        if not active_items:
            self._reset_shipping(cart)
            return

        payload = {
            "items": [
                {
                    "product_id": item.sku,
                    "quantity": item.quantity,
                }
                for item in active_items
                if item.sku
            ],
            "postcode": postcode,
        }

        response = await calculate_cart_shipping(payload)

        self._apply_response(cart, response)


    def _apply_response(self, cart: Cart, response: dict):
        cart.shipping = Decimal(str(response.get("total_shipping_cost", 0)))

        shipping_map = {
            item["product_identifier"]: item
            for item in response.get("items", [])
        }

        for cart_item in cart.items:

            if not getattr(cart_item, "is_active", True):
                cart_item.shipping_cost = Decimal("0.00")
                cart_item.is_shippable = False
                continue
            
            shipping_info = shipping_map.get(cart_item.sku)

            if not shipping_info:
                cart_item.is_shippable = False
                cart_item.shipping_cost = Decimal("0.00")
                continue

            if shipping_info["shipping_type"] == "NOT_SHIPPABLE":
                cart_item.is_shippable = False
                cart_item.shipping_cost = Decimal("0.00")
            else:
                cart_item.is_shippable = True
                cart_item.shipping_cost = Decimal(
                    str(shipping_info.get("shipping_cost") or 0)
                )

    def _reset_shipping(self, cart: Cart):
        cart.shipping = Decimal("0.00")
        for item in cart.items:
            if not getattr(item, "is_active", True):
                item.shipping_cost = Decimal("0.00")
                item.is_shippable = False
                continue

            item.shipping_cost = Decimal("0.00")
            item.is_shippable = True
