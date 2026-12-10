from typing import Generator, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models.user import User
from app.services import auth_epoch

security = HTTPBearer()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = jwt.decode(
            credentials.credentials, settings.SECRET_KEY, algorithms=["HS256"]
        )
        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    # A token issued before the last forced logout is spent. Tokens carry no
    # expiry of their own, so this is the only thing that can end a session
    # someone never signed out of — which is how one site spent months
    # operating under the shared admin account.
    if int(payload.get("epoch") or 0) < auth_epoch.current(db):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "session_expired",
                    "message": "系統已重新部署，請以自己的帳號重新登入。"},
        )

    user = db.query(User).filter(User.id == int(user_id)).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Allow only admin accounts. Used to gate the admin console endpoints."""
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return user


def can_see_all_domains(user: Optional[User]) -> bool:
    """Admins see every site; everyone else is scoped to their own AD domain."""
    return bool(user and user.role == "admin")


def scope_lots_by_domain(query, user: Optional[User]):
    """Restrict a query that selects/joins `Lot` to the rows the user may see.

    Admins (and, defensively, an unidentified caller) see all sites; a regular
    site user sees only lots tagged with their own domain. Legacy lots
    (domain IS NULL) are therefore invisible to site users and visible to admins.
    """
    from app.models.lot import Lot
    if can_see_all_domains(user) or user is None:
        return query
    return query.filter(Lot.domain == user.domain)


def scope_formats_by_domain(query, user: Optional[User]):
    """Restrict a query selecting `VendorFormat` to the user's own site's
    templates. Admins see all. Used to list templates, to pick which templates
    upload detection tries, and to gate editing — so one site never sees,
    edits or parses with another site's template.

    Unassigned (不分廠區) templates are not included. They used to count as
    every site's, which left 徐州 looking at a row it could neither correct
    nor delete, and had upload detection try it on every site's files. Only
    an administrator sees them now, and can give them a 廠區 or remove them.

    A site account with no 廠區 sees nothing: comparing against None would
    become `IS NULL` and show it exactly the unassigned templates."""
    from sqlalchemy import false, or_, select
    from app.models.vendor import VendorFormat, VendorFormatDomain
    # Ordered so template ranking is reproducible: _best_format_parser keeps the
    # first of two templates that tie on score, and without an ORDER BY that
    # "first" is whatever order MySQL happened to return -- the same file could
    # import under a different template on a different day.
    if not (can_see_all_domains(user) or user is None):
        if not user.domain:
            return query.filter(false())
        # Its own site's, plus any another site has shared with it (migration 034).
        shared = select(VendorFormatDomain.vendor_format_id).where(
            VendorFormatDomain.domain == user.domain)
        query = query.filter(or_(VendorFormat.domain == user.domain,
                                 VendorFormat.id.in_(shared)))
    return query.order_by(VendorFormat.id)


def formats_for_site(query, site: str):
    """Narrow a `VendorFormat` query to the templates one 廠區 may use."""
    from sqlalchemy import or_, select
    from app.models.vendor import VendorFormat, VendorFormatDomain
    shared = select(VendorFormatDomain.vendor_format_id).where(VendorFormatDomain.domain == site)
    return query.filter(or_(VendorFormat.domain == site, VendorFormat.id.in_(shared)))


def format_sites(fmt) -> set:
    """Every 廠區 that may use a template: its own and those it is shared with."""
    sites = set(fmt.shared_domains)
    if fmt.domain:
        sites.add(fmt.domain)
    return sites


def scope_products_by_domain(query, user: Optional[User]):
    """Restrict a query selecting/joining `Product` to the user's site. Admins
    (and an unidentified caller) see all sites; a site user sees only their
    domain's products (and thus their own specs/rules, which hang off products)."""
    from app.models.product import Product
    if can_see_all_domains(user) or user is None:
        return query
    return query.filter(Product.domain == user.domain)


def assert_lot_visible(lot, user: Optional[User]) -> None:
    """Raise 404 (not 403, to avoid leaking existence) when a site user asks for
    a lot outside their domain."""
    if can_see_all_domains(user) or user is None:
        return
    if lot.domain != user.domain:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lot not found")


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """Best-effort current user from the Bearer token; returns None instead of
    raising when absent/invalid.

    Only for the upload *preview* step, which needs the caller's domain to pick
    which site templates to try but must still respond when the token is stale.
    Do NOT use this to gate data access: the domain-scoping helpers treat a None
    user as "sees everything", so an endpoint reading lots/wafers must depend on
    `get_current_user` instead."""
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    token = auth[7:].strip()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        user_id = payload.get("sub")
        if user_id is None:
            return None
        if int(payload.get("epoch") or 0) < auth_epoch.current(db):
            return None
        return db.query(User).filter(User.id == int(user_id)).first()
    except (JWTError, ValueError):
        return None
