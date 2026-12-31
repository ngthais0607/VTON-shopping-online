from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limiter import limiter
from app.core.schemas import Page
from app.core.security import (
    get_current_admin,
    get_current_user,
)
from app.features.orders import service
from app.features.orders.schemas import (
    CheckoutCommand,
    CheckoutResponse,
    LatePaymentResponse,
    OrderPatchStatus,
    OrderResponse,
    PublicTrackingResponse,
    VietQRWebhookPayload,
    VietQRWebhookResponse,
)
from app.features.users.model import User
from app.integrations.queue import TaskQueue, get_task_queue

router = APIRouter(prefix="/api/v1/orders", tags=["Orders"])


@router.post(
    "/vietqr-webhook",
    response_model=VietQRWebhookResponse,
    summary="VietQR payment confirmation webhook",
)
@limiter.limit("60/minute")
def vietqr_webhook(
    request: Request,
    payload: VietQRWebhookPayload,
    background_tasks: BackgroundTasks,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    db: Session = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
):
    result = service.process_vietqr_webhook(db, payload, x_webhook_secret)
    if result.status == "success":
        for order_id in result.order_ids:
            service._dispatch_email(
                queue,
                "send_payment_received_email_task",
                order_id,
                background_tasks=background_tasks,
            )
    return result


@router.post(
    "/checkout-cart",
    response_model=CheckoutResponse,
    response_model_exclude_unset=True,
    status_code=status.HTTP_201_CREATED,
    summary="Checkout multi-item cart",
)
@limiter.limit("20/minute")
def checkout_cart(
    request: Request,
    command: CheckoutCommand,
    background_tasks: BackgroundTasks,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=1,
        max_length=64,
        pattern=r"\S",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: TaskQueue = Depends(get_task_queue),
):
    return service.checkout_cart(
        db,
        current_user,
        command,
        queue,
        background_tasks=background_tasks,
        idempotency_key=idempotency_key,
    )


@router.post(
    "/track/{public_code}/reorder",
    response_model=CheckoutResponse,
    response_model_exclude_unset=True,
    status_code=status.HTTP_201_CREATED,
    summary="Order again from an expired or cancelled order",
)
def reorder(
    public_code: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: TaskQueue = Depends(get_task_queue),
):
    return service.reorder_order(
        db, public_code, current_user, queue, background_tasks=background_tasks
    )


@router.get("", response_model=Page[OrderResponse], summary="Get all orders")
def get_orders(
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    return service.list_orders(db, limit, offset)


@router.get(
    "/late-payments",
    response_model=Page[LatePaymentResponse],
    summary="List exceptional payments for admin manual reconciliation",
)
def get_late_payments(
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    return service.list_late_payments(db, limit, offset)


@router.get("/{order_id:int}", response_model=OrderResponse, summary="Get order by ID")
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.get_order_for_user(db, order_id, current_user)


@router.put(
    "/{order_id}/status",
    response_model=OrderResponse,
    summary="Update order status",
)
def update_order_status(
    order_id: int,
    command: OrderPatchStatus,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
    queue: TaskQueue = Depends(get_task_queue),
):
    return service.change_order_status(
        db, order_id, command.status, queue, background_tasks=background_tasks
    )


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Customer cancel an eligible order",
)
def customer_cancel_order(
    order_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    queue: TaskQueue = Depends(get_task_queue),
):
    return service.cancel_customer_order(
        db, order_id, current_user, queue, background_tasks=background_tasks
    )


@router.get(
    "/user/{user_id}",
    response_model=Page[OrderResponse],
    summary="Get orders by user ID",
)
def get_orders_by_user(
    user_id: int,
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.list_user_orders(
        db, user_id, current_user, limit=limit, offset=offset
    )


@router.get(
    "/track/{public_code}",
    response_model=PublicTrackingResponse,
    response_model_exclude_unset=True,
    summary="Track order status by public code",
)
def track_order_public(
    public_code: str,
    db: Session = Depends(get_db),
):
    return service.track_order_by_public_code(db, public_code)
