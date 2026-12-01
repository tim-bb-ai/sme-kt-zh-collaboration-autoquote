from typing import Annotated

from fastapi import APIRouter, Depends

from auto_quote.auth.auth_provider import AuthProvider, User
from auto_quote.controllers.customer_directory import Customer, CustomerDirectory
from auto_quote.errors import NotFoundError
from auto_quote.routes.paths import ApiPaths


def create_customers_router(customer_directory: CustomerDirectory, auth_provider: AuthProvider) -> APIRouter:
    router = APIRouter()
    CurrentUser = Annotated[User, Depends(auth_provider.get_current_user)]

    # Suggestions while the salesperson types into a customer field.
    @router.get(ApiPaths.CUSTOMERS)
    async def search_customers(query: str, user: CurrentUser) -> list[Customer]:
        return customer_directory.search(query)

    @router.get(ApiPaths.CUSTOMER)
    async def get_customer(number: str, user: CurrentUser) -> Customer:
        customer = customer_directory.find(number)
        if customer is None:
            raise NotFoundError("Customer", number)
        return customer

    return router
