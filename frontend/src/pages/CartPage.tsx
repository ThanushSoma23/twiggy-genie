import { ArrowRight, Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { DietBadge } from '../components/common/DietBadge';
import { useAppState } from '../context/AppContext';
import { formatINR } from '../data/mockData';

export function CartPage() {
  const {
    isBackendConnected,
    isLoadingCatalog,
    getRestaurantById,
    cart,
    cartValidationErrors,
    safetyDisclaimer,
    isCartBusy,
    subtotal,
    deliveryFee,
    tax,
    totalAmount,
    updateQuantity,
    removeFromCart,
    clearCart,
  } = useAppState();

  if (cart.length === 0) {
    return (
      <div className="mx-auto max-w-2xl rounded-[28px] border border-cream-border bg-cream-card p-12 text-center shadow-card">
        <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-orange-soft text-orange-brand">
          <ShoppingBag className="h-7 w-7" />
        </div>
        <h1 className="font-serif text-3xl font-bold text-charcoal">Your cart is empty</h1>
        <p className="mx-auto mt-2 max-w-sm text-sm text-charcoal-soft">
          Add something delicious from our curated restaurants or let Genie surprise you.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <Link
            to="/explore"
            className="inline-flex items-center gap-2 rounded-full bg-orange-brand px-6 py-3 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover"
          >
            Browse menu
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            to="/genie"
            className="inline-flex items-center gap-2 rounded-full border border-cream-border bg-white px-6 py-3 text-sm font-semibold text-charcoal transition hover:bg-cream-deep"
          >
            Ask Genie
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-7 pb-8">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
        <div>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            Ready to feast
          </p>
          <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
            Your <span className="italic text-forest">cart</span>
          </h1>
        </div>
        <button
          type="button"
          disabled={isCartBusy}
          onClick={() => void clearCart()}
          className="self-start text-xs font-semibold text-charcoal-muted transition hover:text-red-600 disabled:opacity-50 sm:self-auto"
        >
          Clear cart
        </button>
      </div>

      {cartValidationErrors.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-3 text-xs text-amber-900">
          {cartValidationErrors.join(' ')}
        </div>
      )}

      <div className="grid gap-7 lg:grid-cols-[1fr_360px]">
        {/* Items list grouped by restaurant */}
        <div className="space-y-5">
          {Object.entries(
            cart.reduce<Record<string, typeof cart>>((acc, item) => {
              const key = item.dish.restaurantId;
              (acc[key] ??= []).push(item);
              return acc;
            }, {}),
          ).map(([restId, items]) => {
            const rawRestName =
              getRestaurantById(restId)?.name || items[0]?.dish.restaurantName || '';
            const safeRestName =
              rawRestName && !/^R\d{3,}$/i.test(rawRestName)
                ? rawRestName
                : isLoadingCatalog
                  ? 'Loading restaurant…'
                  : 'Restaurant';
            const restName = safeRestName;
            return (
              <div key={restId} className="space-y-3">
                <div className="flex items-center justify-between rounded-2xl border border-cream-border bg-forest px-5 py-4 text-cream">
                  <div>
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-gold">
                      Ordering from
                    </p>
                    <Link
                      to={`/restaurants/${restId}`}
                      className="font-serif text-xl font-semibold text-white hover:text-gold"
                    >
                      {restName}
                    </Link>
                  </div>
                  <Link
                    to={`/restaurants/${restId}`}
                    className="rounded-full bg-white/10 px-4 py-1.5 text-xs font-semibold text-cream transition hover:bg-white/20"
                  >
                    Add more
                  </Link>
                </div>

                <div className="divide-y divide-cream-border overflow-hidden rounded-2xl border border-cream-border bg-cream-card shadow-card">
                  {items.map(({ dish, quantity }) => (
                    <div
                      key={dish.id}
                      className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:p-5"
                    >
                      <img
                        src={dish.image}
                        alt={dish.name}
                        className="h-24 w-full rounded-xl object-cover sm:h-20 sm:w-20 sm:shrink-0"
                      />

                      <div className="min-w-0 flex-1">
                        <DietBadge vegType={dish.vegType} jainFriendly={dish.jainFriendly} compact />
                        <h3 className="mt-1 font-serif text-lg font-semibold text-charcoal">
                          {dish.name}
                        </h3>
                        <p className="text-xs font-medium text-charcoal-muted">
                          {formatINR(dish.price)} each
                          {rawRestName && !/^R\d{3,}$/i.test(rawRestName)
                            ? ` · ${rawRestName}`
                            : ''}
                        </p>
                      </div>

                      <div className="flex items-center justify-between gap-4 sm:justify-end">
                        <div className="inline-flex items-center gap-1 rounded-full border border-cream-border bg-white px-1.5 py-1">
                          <button
                            type="button"
                            disabled={isCartBusy}
                            onClick={() => void updateQuantity(dish.id, quantity - 1)}
                            className="flex h-7 w-7 items-center justify-center rounded-full text-charcoal transition hover:bg-cream-deep disabled:opacity-50"
                            aria-label={`Decrease ${dish.name}`}
                          >
                            <Minus className="h-3.5 w-3.5" />
                          </button>
                          <span className="min-w-[1.5rem] text-center text-sm font-bold text-charcoal">
                            {quantity}
                          </span>
                          <button
                            type="button"
                            disabled={isCartBusy}
                            onClick={() => void updateQuantity(dish.id, quantity + 1)}
                            className="flex h-7 w-7 items-center justify-center rounded-full text-charcoal transition hover:bg-cream-deep disabled:opacity-50"
                            aria-label={`Increase ${dish.name}`}
                          >
                            <Plus className="h-3.5 w-3.5" />
                          </button>
                        </div>

                        <span className="min-w-[68px] text-right font-serif text-lg font-bold text-charcoal">
                          {formatINR(dish.price * quantity)}
                        </span>

                        <button
                          type="button"
                          disabled={isCartBusy}
                          onClick={() => void removeFromCart(dish.id)}
                          className="rounded-lg p-1.5 text-charcoal-muted transition hover:bg-red-50 hover:text-red-600 disabled:opacity-50"
                          aria-label={`Remove ${dish.name}`}
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>

        {/* Summary card */}
        <aside className="h-fit space-y-5 rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
          <h2 className="font-serif text-xl font-semibold text-charcoal">Bill summary</h2>
          <dl className="space-y-3 text-sm">
            <div className="flex justify-between text-charcoal-soft">
              <dt>Subtotal</dt>
              <dd className="font-semibold text-charcoal">{formatINR(subtotal)}</dd>
            </div>
            <div className="flex justify-between text-charcoal-soft">
              <dt>Delivery fee</dt>
              <dd className="font-semibold text-charcoal">{formatINR(deliveryFee)}</dd>
            </div>
            <div className="flex justify-between text-charcoal-soft">
              <dt>Taxes &amp; charges (5%)</dt>
              <dd className="font-semibold text-charcoal">{formatINR(tax)}</dd>
            </div>
            <div className="flex justify-between border-t border-cream-border pt-3.5 text-base font-bold text-charcoal">
              <dt className="font-serif text-lg">Total</dt>
              <dd className="font-serif text-xl">{formatINR(totalAmount)}</dd>
            </div>
          </dl>

          <Link
            to="/checkout"
            className="flex w-full items-center justify-center gap-2 rounded-full bg-orange-brand px-6 py-3.5 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover"
          >
            Proceed to checkout
            <ArrowRight className="h-4 w-4" />
          </Link>

          <Link
            to="/explore"
            className="block w-full rounded-full border border-cream-border bg-white py-3 text-center text-xs font-semibold text-charcoal-soft transition hover:bg-cream"
          >
            Continue shopping
          </Link>

          {isBackendConnected && safetyDisclaimer && (
            <p className="text-[11px] leading-relaxed text-charcoal-muted">{safetyDisclaimer}</p>
          )}
        </aside>
      </div>
    </div>
  );
}
