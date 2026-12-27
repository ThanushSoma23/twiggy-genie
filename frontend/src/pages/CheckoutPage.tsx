import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  CreditCard,
  MapPin,
  ShieldCheck,
  Smartphone,
  Wallet,
} from 'lucide-react';
import { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAppState } from '../context/AppContext';
import { formatINR } from '../data/mockData';
import { APIRequestError, BackendOrderPreviewResponse } from '../services/apiClient';
import { DemoOrder } from '../types';

const PAYMENT_OPTIONS = [
  { id: 'UPI (Demo)', label: 'UPI', desc: 'Visual demo only — no charge', icon: Smartphone },
  { id: 'Card (Demo)', label: 'Credit / Debit Card', desc: 'Visual demo only — no card collected', icon: CreditCard },
  { id: 'Pay on Delivery (Demo)', label: 'Pay on Delivery', desc: 'Visual demo option', icon: Wallet },
];

export function CheckoutPage() {
  const {
    isBackendConnected,
    isLoadingCatalog,
    getRestaurantById,
    deliveryDestinations,
    groupOrder,
    updateDeliveryDestinationAddress,
    updateGroupRecipient,
    cart,
    cartRestaurantName,
    subtotal,
    deliveryFee,
    tax,
    totalAmount,
    profile,
    placeDemoOrder,
    previewOrder,
    confirmOrderAll,
  } = useAppState();
  const [address, setAddress] = useState(profile.defaultAddress);
  const [paymentMethod, setPaymentMethod] = useState(PAYMENT_OPTIONS[0].id);
  const [placedOrders, setPlacedOrders] = useState<DemoOrder[] | null>(null);
  const placedOrder = placedOrders?.[0] ?? null;
  const [highValueAck, setHighValueAck] = useState(false);

  const [preview, setPreview] = useState<BackendOrderPreviewResponse | null>(null);
  const [confirmIdempotencyKey, setConfirmIdempotencyKey] = useState<string>('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!address && profile.defaultAddress) {
      setAddress(profile.defaultAddress);
    }
  }, [address, profile.defaultAddress]);

  const effectiveSubtotal = preview
    ? Number(preview.combined_subtotal ?? preview.order.subtotal)
    : subtotal;
  const effectiveDeliveryFee = preview
    ? Number(preview.combined_delivery_fee ?? preview.order.delivery_fee)
    : deliveryFee;
  const effectiveTax = preview
    ? Number(preview.combined_tax ?? preview.order.tax)
    : tax;
  const effectiveTotal = preview
    ? Number(preview.combined_total_amount ?? preview.order.total_amount)
    : totalAmount;
  const isHighValue = preview
    ? preview.requires_high_value_confirmation
    : effectiveTotal > 2000;

  if (placedOrder) {
    return (
      <div className="mx-auto max-w-xl rounded-[28px] border border-cream-border bg-cream-card p-10 text-center shadow-card">
        <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-full bg-forest text-gold shadow-sm">
          <CheckCircle2 className="h-8 w-8" />
        </div>
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
          {isBackendConnected ? 'Order confirmed' : 'Demo order confirmed'}
        </p>
        <h1 className="mt-2 font-serif text-3xl font-bold text-charcoal">
          {placedOrders && placedOrders.length > 1
            ? `All ${placedOrders.length} destination orders confirmed!`
            : 'Your feast is on the way!'}
        </h1>
        <p className="mt-2 text-sm text-charcoal-soft">
          {placedOrders && placedOrders.length > 1 ? (
            <>
              Group reference{' '}
              <strong className="font-mono text-xs text-charcoal">
                {placedOrder.checkoutGroupId || placedOrder.groupOrderId || placedOrder.orderNumber}
              </strong>{' '}
              has been saved to your order history (demo checkout — no real payment was processed).
            </>
          ) : (
            <>
              Order <strong className="text-charcoal">{placedOrder.orderNumber}</strong> from{' '}
              {placedOrder.restaurantName}{' '}
              {isBackendConnected
                ? 'has been saved to your Twiggy Genie order history (demo checkout — no real payment).'
                : 'has been recorded in local demo history. No real payment was processed.'}
            </>
          )}
        </p>
        {placedOrders && placedOrders.length > 1 ? (
          <div className="mt-6 space-y-2.5 text-left">
            {placedOrders.map((ord) => (
              <div
                key={ord.id}
                className="rounded-2xl border border-cream-border bg-cream p-3.5 text-xs"
              >
                <div className="flex items-center justify-between font-semibold text-charcoal">
                  <span>
                    {ord.recipientName ? `${ord.recipientName} (${ord.recipientCity || ''})` : ord.restaurantName}
                  </span>
                  <span>{formatINR(ord.totalAmount)}</span>
                </div>
                <p className="mt-0.5 text-charcoal-muted">
                  Order {ord.orderNumber} · {ord.restaurantName} · {ord.deliveryAddress}
                </p>
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-6 rounded-2xl border border-cream-border bg-cream p-4 text-left text-sm">
            <div className="flex justify-between">
              <span className="text-charcoal-soft">
                Estimated arrival{placedOrder.etaIsProvisional ? ' (provisional)' : ' (demo)'}
              </span>
              <span className="font-semibold text-charcoal">~{placedOrder.etaMinutes} mins</span>
            </div>
            <div className="mt-2 flex justify-between">
              <span className="text-charcoal-soft">Total amount</span>
              <span className="font-serif text-base font-bold text-charcoal">
                {formatINR(placedOrder.totalAmount)}
              </span>
            </div>
            <div className="mt-2 flex justify-between gap-4">
              <span className="text-charcoal-soft">Delivering to</span>
              <span className="text-right font-medium text-charcoal">{placedOrder.deliveryAddress}</span>
            </div>
          </div>
        )}
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <Link
            to="/orders"
            className="rounded-full bg-forest px-6 py-3 text-sm font-semibold text-cream transition hover:bg-forest-light"
          >
            View my orders
          </Link>
          <Link
            to="/"
            className="rounded-full border border-cream-border bg-white px-6 py-3 text-sm font-semibold text-charcoal transition hover:bg-cream-deep"
          >
            Back home
          </Link>
        </div>
      </div>
    );
  }

  if (cart.length === 0) {
    return (
      <div className="mx-auto max-w-xl rounded-[28px] border border-cream-border bg-cream-card p-10 text-center shadow-card">
        <h1 className="font-serif text-2xl font-bold text-charcoal">Nothing to check out yet</h1>
        <p className="mt-2 text-sm text-charcoal-soft">Add items to your cart first.</p>
        <Link
          to="/explore"
          className="mt-6 inline-block rounded-full bg-orange-brand px-6 py-3 text-sm font-semibold text-white"
        >
          Explore dishes
        </Link>
      </div>
    );
  }

  const activeDestIds = Array.from(
    new Set(cart.map((i) => i.destinationId || deliveryDestinations[0]?.id || 'dest-primary')),
  );
  const isGroupCheckout = Boolean(
    activeDestIds.length > 1 || (groupOrder && groupOrder.recipients.length > 0),
  );
  const destinationEntries = activeDestIds.map((destId) => {
    const dest = deliveryDestinations.find((d) => d.id === destId);
    const rcp = groupOrder?.recipients.find((r) => r.id === destId);
    const items = cart.filter(
      (i) => (i.destinationId || deliveryDestinations[0]?.id || 'dest-primary') === destId,
    );
    const destAddress = (
      rcp?.address ?? (dest?.isPrimary ? address : dest?.address ?? '')
    ).trim();
    return { destId, dest, rcp, items, destAddress };
  });
  const missingGroupAddress =
    isGroupCheckout &&
    destinationEntries.some((entry) => (entry.rcp || !entry.dest?.isPrimary) && entry.destAddress.length < 3);
  const effectivePrimaryAddress =
    address.trim() || destinationEntries.find((entry) => entry.destAddress.length >= 3)?.destAddress || '';

  const resetPreview = () => {
    if (preview) {
      setPreview(null);
      setConfirmIdempotencyKey('');
      setHighValueAck(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanedAddress = effectivePrimaryAddress;
    if (missingGroupAddress) {
      setErrorMsg('Please enter a complete delivery address (at least 3 characters) for every recipient.');
      return;
    }
    if (!cleanedAddress) return;
    setErrorMsg(null);

    if (!isBackendConnected) {
      if (isHighValue && !highValueAck) return;
      const order = placeDemoOrder(cleanedAddress, paymentMethod);
      if (order) setPlacedOrders([order]);
      return;
    }

    if (cleanedAddress.length < 3) {
      setErrorMsg('Please enter a delivery address (at least 3 characters).');
      return;
    }

    setIsSubmitting(true);
    try {
      if (!preview) {
        const res = await previewOrder(cleanedAddress);
        setPreview(res);
        setConfirmIdempotencyKey(`confirm-${crypto.randomUUID()}`);
        setHighValueAck(false);
        return;
      }

      if (isHighValue && !highValueAck) {
        setErrorMsg(
          'Please confirm the high-value order checkbox before placing this order.',
        );
        return;
      }

      const confirmedAll = await confirmOrderAll({
        orderId: preview.order.id,
        confirmationToken: preview.confirmation_token,
        idempotencyKey: confirmIdempotencyKey || `confirm-${crypto.randomUUID()}`,
        highValueConfirmed: isHighValue ? highValueAck : false,
        deliveryAddress: preview.order.delivery_address,
      });
      setPlacedOrders(confirmedAll);
    } catch (err) {
      if (err instanceof APIRequestError && err.code === 'high_value_confirmation_required') {
        setHighValueAck(false);
        setErrorMsg(err.message);
      } else {
        setErrorMsg(
          err instanceof APIRequestError
            ? err.message
            : 'Order request failed. Please try again.',
        );
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={(e) => void handleSubmit(e)} className="space-y-7 pb-8">
      <Link
        to="/cart"
        className="inline-flex items-center gap-2 text-sm font-semibold text-charcoal-soft transition hover:text-orange-brand"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to cart
      </Link>

      <div>
        <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
          {isBackendConnected
            ? preview
              ? 'Step 2 of 2 · Confirm preview'
              : 'Step 1 of 2 · Preview checkout'
            : 'Visual demo checkout'}
        </p>
        <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
          Review &amp; <span className="italic text-forest">confirm</span>
        </h1>
      </div>

      {errorMsg && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {errorMsg}
        </div>
      )}

      <div className="grid gap-7 lg:grid-cols-[1fr_380px]">
        <div className="space-y-6">
          {/* Delivery address */}
          {!isGroupCheckout && (
            <section className="rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
              <h2 className="mb-4 flex items-center gap-2 font-serif text-xl font-semibold text-charcoal">
                <MapPin className="h-5 w-5 text-orange-brand" />
                Delivery address
              </h2>
              <textarea
                required
                rows={3}
                value={address}
                onChange={(e) => {
                  setAddress(e.target.value);
                  resetPreview();
                }}
                placeholder="Enter street address, landmark, city..."
                className="w-full rounded-2xl border border-cream-border bg-white p-4 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:outline-none focus:ring-2 focus:ring-orange-brand/15"
              />
            </section>
          )}

          {/* Payment method visual demo */}
          <section className="rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
            <h2 className="mb-1 font-serif text-xl font-semibold text-charcoal">
              Payment method (demo only)
            </h2>
            <p className="mb-4 text-xs text-charcoal-muted">
              Do not enter real payment details. No transactions or charges are processed.
            </p>
            <div className="space-y-3">
              {PAYMENT_OPTIONS.map(({ id, label, desc, icon: Icon }) => {
                const selected = paymentMethod === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setPaymentMethod(id)}
                    className={`flex w-full items-center gap-4 rounded-2xl border p-4 text-left transition ${
                      selected
                        ? 'border-forest bg-forest/5 ring-1 ring-forest/20'
                        : 'border-cream-border bg-white hover:bg-cream'
                    }`}
                  >
                    <span
                      className={`flex h-10 w-10 items-center justify-center rounded-xl ${
                        selected ? 'bg-forest text-gold' : 'bg-cream text-charcoal-soft'
                      }`}
                    >
                      <Icon className="h-5 w-5" />
                    </span>
                    <div className="flex-1">
                      <p className="text-sm font-semibold text-charcoal">{label}</p>
                      <p className="text-xs text-charcoal-muted">{desc}</p>
                    </div>
                    <span
                      className={`h-4 w-4 rounded-full border-2 ${
                        selected ? 'border-orange-brand bg-orange-brand' : 'border-cream-border'
                      }`}
                    />
                  </button>
                );
              })}
            </div>
          </section>

          {/* Delivery destinations */}
          {isGroupCheckout && (
            <section className="space-y-3 rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
              <h2 className="flex items-center gap-2 font-serif text-xl font-semibold text-charcoal">
                <MapPin className="h-5 w-5 text-orange-brand" />
                {groupOrder
                  ? `${groupOrder.name} (${destinationEntries.length} destination${destinationEntries.length === 1 ? '' : 's'})`
                  : `Combined checkout (${destinationEntries.length} destinations)`}
              </h2>
              <p className="text-xs text-charcoal-muted">
                {groupOrder ? `${groupOrder.occasion} · ` : ''}Each destination receives its own
                address-linked order under one combined checkout (demo only — no real payment).
              </p>
              {destinationEntries.map(({ destId, dest, rcp, items: destItems }, idx) => {
                if (!dest && !rcp) return null;
                const destSub = destItems.reduce(
                  (sum, i) => sum + i.dish.price * i.quantity,
                  0,
                );
                const destCity = rcp?.city || dest?.city || '';
                const destLabel = rcp?.name || dest?.label || 'Destination';
                const destPhone = rcp?.phone || dest?.recipientPhone || '';
                const destInstructions = rcp?.instructions || dest?.deliveryInstructions || '';
                const destAddr = rcp?.address ?? (dest?.isPrimary ? address : dest?.address ?? '');
                const previewGroup = preview?.orders?.find((grp) => {
                  const s = grp.order.safety_summary as Record<string, unknown> | null | undefined;
                  return s?.recipient_id === destId || s?.destination_id === destId;
                });
                const destRests = Array.from(
                  new Set(
                    destItems
                      .map((i) => getRestaurantById(i.dish.restaurantId)?.name || i.dish.restaurantName)
                      .filter(Boolean),
                  ),
                ).join(', ');
                return (
                  <div
                    key={destId}
                    className="space-y-2 rounded-2xl border border-cream-border bg-white p-4"
                  >
                    <div className="flex items-center justify-between text-xs font-semibold text-charcoal">
                      <span>
                        Destination {idx + 1}: {destLabel} ({destCity})
                      </span>
                      <span>
                        {previewGroup
                          ? formatINR(Number(previewGroup.order.total_amount))
                          : formatINR(destSub)}
                      </span>
                    </div>
                    {(destRests || destPhone || destInstructions) && (
                      <p className="text-[11px] text-charcoal-muted">
                        {[destRests, destPhone, destInstructions].filter(Boolean).join(' · ')}
                      </p>
                    )}
                    <ul className="space-y-0.5 text-[11px] text-charcoal-muted">
                      {destItems.map((di) => (
                        <li key={di.dish.id}>
                          {di.quantity} × {di.dish.name} — {formatINR(di.dish.price * di.quantity)}
                        </li>
                      ))}
                    </ul>
                    {previewGroup && (
                      <p className="rounded-lg bg-cream/60 px-2.5 py-1.5 text-[11px] text-charcoal-soft">
                        Subtotal {formatINR(Number(previewGroup.order.subtotal))} · Delivery{' '}
                        {formatINR(Number(previewGroup.order.delivery_fee))} · Tax{' '}
                        {formatINR(Number(previewGroup.order.tax))} · Destination total{' '}
                        <strong className="text-charcoal">
                          {formatINR(Number(previewGroup.order.total_amount))}
                        </strong>
                      </p>
                    )}
                    <input
                      type="text"
                      required
                      minLength={3}
                      value={destAddr}
                      onChange={(e) => {
                        if (rcp) {
                          updateGroupRecipient(rcp.id, { address: e.target.value });
                        } else if (dest?.isPrimary) {
                          setAddress(e.target.value);
                        } else if (dest) {
                          updateDeliveryDestinationAddress(dest.id, e.target.value);
                        }
                        resetPreview();
                      }}
                      placeholder={`Full delivery address in ${destCity}...`}
                      className="w-full rounded-xl border border-cream-border px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                    />
                  </div>
                );
              })}
            </section>
          )}

          {preview && (
            <section className="rounded-2xl border border-forest/25 bg-forest/5 p-4 text-xs text-charcoal-soft">
              <p className="font-semibold text-charcoal">
                {preview.is_multi_restaurant && preview.orders && preview.orders.length > 1
                  ? `Combined preview ready · ${preview.orders.length} separate orders (${preview.orders.map((o) => o.order.order_number).join(', ')})`
                  : `Order preview ready · ${preview.order.order_number}`}
              </p>
              <p className="mt-1">
                {preview.eta.estimate_label} ({preview.eta.total_eta_minutes} mins).{' '}
                {preview.eta.disclaimer}
              </p>
            </section>
          )}

          {isHighValue && (!isBackendConnected || preview) && (
            <label className="flex items-start gap-3 rounded-2xl border border-gold bg-gold-soft/50 p-4 text-sm text-charcoal">
              <input
                type="checkbox"
                checked={highValueAck}
                onChange={(e) => setHighValueAck(e.target.checked)}
                className="mt-1 h-4 w-4 accent-orange-brand"
              />
              <span>
                <strong className="flex items-center gap-1.5 font-semibold">
                  <AlertCircle className="h-4 w-4 text-orange-brand" />
                  High-value order confirmation (&gt; ₹2,000)
                </strong>
                <span className="mt-0.5 block text-xs text-charcoal-soft">
                  I explicitly confirm placing this order totaling {formatINR(effectiveTotal)}.
                </span>
              </span>
            </label>
          )}
        </div>

        {/* Order summary */}
        <aside className="h-fit space-y-5 rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
              Order summary
            </p>
            <h2 className="mt-0.5 font-serif text-xl font-semibold text-charcoal">
              {cartRestaurantName}
            </h2>
          </div>

          <ul className="divide-y divide-cream-border text-sm">
            {cart.map(({ dish, quantity }) => (
              <li key={dish.id} className="flex justify-between gap-3 py-2.5">
                <span className="text-charcoal-soft">
                  {quantity} × {dish.name}
                  <span className="block text-[11px] text-charcoal-muted">
                    {(() => {
                      const resolved =
                        getRestaurantById(dish.restaurantId)?.name || dish.restaurantName || '';
                      if (resolved && !/^R\d{3,}$/i.test(resolved)) return resolved;
                      return isLoadingCatalog ? 'Loading restaurant…' : 'Restaurant';
                    })()}
                  </span>
                </span>
                <span className="shrink-0 font-semibold text-charcoal">
                  {formatINR(dish.price * quantity)}
                </span>
              </li>
            ))}
          </ul>

          <dl className="space-y-2.5 border-t border-cream-border pt-4 text-sm">
            <div className="flex justify-between text-charcoal-soft">
              <dt>Subtotal</dt>
              <dd>{formatINR(effectiveSubtotal)}</dd>
            </div>
            <div className="flex justify-between text-charcoal-soft">
              <dt>Delivery charge</dt>
              <dd>{formatINR(effectiveDeliveryFee)}</dd>
            </div>
            <div className="flex justify-between text-charcoal-soft">
              <dt>Taxes (5%)</dt>
              <dd>{formatINR(effectiveTax)}</dd>
            </div>
            <div className="flex justify-between border-t border-cream-border pt-3 font-serif text-lg font-bold text-charcoal">
              <dt>Total</dt>
              <dd>{formatINR(effectiveTotal)}</dd>
            </div>
          </dl>

          <button
            type="submit"
            disabled={
              isSubmitting ||
              missingGroupAddress ||
              !effectivePrimaryAddress ||
              ((!isBackendConnected || Boolean(preview)) && isHighValue && !highValueAck)
            }
            className="w-full rounded-full bg-orange-brand px-6 py-3.5 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isSubmitting
              ? preview
                ? 'Confirming order...'
                : 'Creating preview...'
              : isBackendConnected
                ? preview
                  ? `Confirm order · ${formatINR(effectiveTotal)}`
                  : `Review & preview · ${formatINR(effectiveTotal)}`
                : `Place demo order · ${formatINR(effectiveTotal)}`}
          </button>

          <p className="flex items-start gap-2 text-[11px] leading-relaxed text-charcoal-muted">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-forest" />
            {preview?.safety_disclaimer ||
              'Dietary & allergen notes rely on declared metadata. ETA estimates are provisional.'}
          </p>
        </aside>
      </div>
    </form>
  );
}
