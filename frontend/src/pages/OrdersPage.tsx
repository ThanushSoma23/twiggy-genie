import { Clock, RotateCcw } from 'lucide-react';
import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAppState } from '../context/AppContext';
import { formatINR } from '../data/mockData';
import { DemoOrder, OrderStatus } from '../types';

const STATUS_STYLE: Record<OrderStatus, { label: string; className: string }> = {
  pending_confirmation: { label: 'Pending', className: 'bg-gold-soft text-gold-text' },
  confirmed: { label: 'Confirmed', className: 'bg-emerald-50 text-emerald-800' },
  preparing: { label: 'Preparing', className: 'bg-orange-soft text-orange-brand' },
  out_for_delivery: { label: 'On the way', className: 'bg-forest text-cream' },
  delivered: { label: 'Delivered', className: 'bg-cream-deep text-charcoal-soft' },
  cancelled: { label: 'Cancelled', className: 'bg-red-50 text-red-700' },
};

function OrderCard({ order, onReorder }: { order: DemoOrder; onReorder: (o: DemoOrder) => void }) {
  const status = STATUS_STYLE[order.status];
  const dateStr = new Date(order.createdAt).toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });

  return (
    <article className="overflow-hidden rounded-3xl border border-cream-border bg-cream-card p-5 shadow-card transition hover:shadow-card-hover">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
        <div className="flex items-start gap-4">
          <img
            src={order.restaurantImage}
            alt={order.restaurantName}
            className="h-16 w-16 shrink-0 rounded-2xl object-cover"
          />
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-charcoal-muted">
                {order.orderNumber}
              </span>
              <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.06em] ${status.className}`}>
                {status.label}
              </span>
              {(order.groupOrderName || order.checkoutGroupId) && (
                <span className="rounded-full bg-forest/10 px-2.5 py-0.5 text-[10px] font-semibold text-forest">
                  {order.groupOrderName
                    ? `${order.groupOrderName}${order.recipientName ? ` · ${order.recipientName}` : ''}`
                    : `Group #${order.checkoutGroupId?.slice(0, 6)}`}
                </span>
              )}
            </div>
            <h3 className="mt-1 font-serif text-xl font-semibold text-charcoal">
              {order.restaurantName}
            </h3>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs text-charcoal-muted">
              <Clock className="h-3.5 w-3.5" />
              {dateStr} · {order.paymentMethod}
            </p>
          </div>
        </div>

        <div className="text-left sm:text-right">
          <p className="font-serif text-xl font-bold text-charcoal">
            {formatINR(order.totalAmount)}
          </p>
          <p className="text-xs text-charcoal-muted">
            {order.items.reduce((sum, i) => sum + i.quantity, 0)} item(s)
          </p>
        </div>
      </div>

      <div className="mt-4 border-t border-cream-border pt-4">
        <ul className="space-y-1 text-sm text-charcoal-soft">
          {order.items.map((item) => (
            <li key={item.dishId} className="flex justify-between gap-3">
              <span>
                {item.quantity} × {item.name}
              </span>
              <span className="font-medium text-charcoal">
                {formatINR(item.unitPrice * item.quantity)}
              </span>
            </li>
          ))}
        </ul>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs text-charcoal-muted">
            Deliver to: <span className="text-charcoal-soft">{order.deliveryAddress}</span>
          </span>
          <button
            type="button"
            onClick={() => onReorder(order)}
            className="inline-flex items-center gap-1.5 rounded-full bg-orange-brand px-4 py-2 text-xs font-semibold text-white transition hover:bg-orange-hover"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reorder
          </button>
        </div>
      </div>
    </article>
  );
}

export function OrdersPage() {
  const {
    isBackendConnected,
    orders,
    isLoadingOrders,
    ordersError,
    refreshOrders,
    reorder,
  } = useAppState();
  const navigate = useNavigate();

  useEffect(() => {
    if (isBackendConnected) {
      void refreshOrders();
    }
  }, [isBackendConnected, refreshOrders]);

  const currentOrders = orders.filter((o) =>
    ['pending_confirmation', 'confirmed', 'preparing', 'out_for_delivery'].includes(o.status),
  );
  const pastOrders = orders.filter((o) => ['delivered', 'cancelled'].includes(o.status));

  const handleReorder = async (order: DemoOrder) => {
    const ok = await reorder(order);
    if (ok) navigate('/cart');
  };

  return (
    <div className="space-y-9 pb-8">
      <div>
        <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
          {isBackendConnected ? 'Live order history' : 'Local demo history'}
        </p>
        <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
          My <span className="italic text-forest">orders</span>
        </h1>
        <p className="mt-1.5 text-[15px] text-charcoal-soft">
          Track active feasts and revisit past favourites with one click.
        </p>
      </div>

      {ordersError && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {ordersError}
        </div>
      )}

      {isLoadingOrders && orders.length === 0 && (
        <p className="text-xs font-medium text-charcoal-muted">Loading orders...</p>
      )}

      <section className="space-y-4">
        <h2 className="font-serif text-2xl font-semibold text-charcoal">
          Current orders ({currentOrders.length})
        </h2>
        {currentOrders.length > 0 ? (
          <div className="space-y-4">
            {currentOrders.map((order) => (
              <OrderCard key={order.id} order={order} onReorder={handleReorder} />
            ))}
          </div>
        ) : (
          <p className="rounded-2xl border border-dashed border-cream-border bg-cream-card p-6 text-sm text-charcoal-muted">
            No active orders right now.
          </p>
        )}
      </section>

      {ordersError && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {ordersError}
        </div>
      )}

      {isLoadingOrders && orders.length === 0 && (
        <p className="text-xs font-medium text-charcoal-muted">Loading orders...</p>
      )}

      <section className="space-y-4">
        <h2 className="font-serif text-2xl font-semibold text-charcoal">
          Past orders ({pastOrders.length})
        </h2>
        {pastOrders.length > 0 ? (
          <div className="space-y-4">
            {pastOrders.map((order) => (
              <OrderCard key={order.id} order={order} onReorder={handleReorder} />
            ))}
          </div>
        ) : (
          <p className="rounded-2xl border border-dashed border-cream-border bg-cream-card p-6 text-sm text-charcoal-muted">
            Your past orders will appear here after checkout.
          </p>
        )}
      </section>
    </div>
  );
}
