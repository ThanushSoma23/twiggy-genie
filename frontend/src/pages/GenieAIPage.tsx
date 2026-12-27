import { Plus, RotateCcw, Send, Sparkles, Users } from 'lucide-react';
import { FormEvent, useEffect, useRef, useState } from 'react';
import { GroupOrderPanel } from '../components/group/GroupOrderPanel';
import { useAppState } from '../context/AppContext';
import { DISHES, formatINR } from '../data/mockData';
import { Dish } from '../types';

const SUGGESTED_PROMPTS = [
  'Plan a birthday party order for friends',
  'Find me something spicy.',
  'Vegetarian dinner without peanuts',
  'Suggest something under ₹300.',
];

export function GenieAIPage() {
  const {
    isBackendConnected,
    chatMessages,
    chatExploreMode,
    setChatExploreMode,
    isSendingChat,
    sendChatMessage,
    resetChat,
    addToCart,
    addDishForRecipient,
    groupOrder,
    profile,
    dishes,
    location,
  } = useAppState();
  const [input, setInput] = useState('');
  const [showGroupPanel, setShowGroupPanel] = useState(Boolean(groupOrder));
  const endRef = useRef<HTMLDivElement>(null);
  const activeRecipient =
    groupOrder?.recipients.find((r) => r.id === groupOrder.activeRecipientId) ??
    groupOrder?.recipients[0] ??
    null;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatMessages, isSendingChat]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isSendingChat) return;
    void sendChatMessage(input);
    setInput('');
  };

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 pb-6">
      {/* Header */}
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="mb-1.5 inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            <Sparkles className="h-3.5 w-3.5" />
            {isBackendConnected ? 'Connected FastAPI assistant' : 'Frontend demo assistant'}
          </p>
          <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[44px]">
            Meet <span className="italic text-forest">Genie.</span>
          </h1>
          <p className="mt-1.5 text-[15px] text-charcoal-soft">
            Your personal food genie, ready to make every craving magical.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => setShowGroupPanel((v) => !v)}
            className={`inline-flex shrink-0 items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold shadow-sm transition ${
              showGroupPanel || groupOrder
                ? 'bg-forest text-cream hover:bg-forest-light'
                : 'border border-orange-brand/40 bg-orange-soft text-orange-brand hover:bg-orange-brand hover:text-white'
            }`}
          >
            <Users className="h-3.5 w-3.5" />
            {groupOrder
              ? `Group Order (${groupOrder.recipients.length})`
              : 'Group Order'}
          </button>
          <button
            type="button"
            onClick={resetChat}
            className="inline-flex shrink-0 items-center gap-2 rounded-full border border-cream-border bg-white px-4 py-2 text-xs font-semibold text-charcoal-soft shadow-sm transition hover:border-orange-brand/40 hover:text-charcoal"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            New chat
          </button>
        </div>
      </div>

      {showGroupPanel && (
        <GroupOrderPanel onClose={() => setShowGroupPanel(false)} />
      )}

      {/* Mode Notice */}
      <div className="rounded-2xl border border-gold/40 bg-gold-soft/45 px-4 py-3 text-xs leading-relaxed text-charcoal-soft">
        <strong className="font-semibold text-charcoal">
          {isBackendConnected ? 'Live API mode:' : 'Demo mode:'}
        </strong>{' '}
        {isBackendConnected
          ? `Connected to FastAPI /api/chat (${location}) respecting your saved diet (`
          : 'This chat uses local sample responses respecting your saved demo diet ('}
        <span className="capitalize">{profile.dietType}</span>
        {profile.allergens.length > 0
          ? ` · excluding ${profile.allergens.map((a) => a.allergen).join(', ')}`
          : ''}
        ).
        {!isBackendConnected && ' It is not yet connected to the live FastAPI AI agent.'}
      </div>

      {/* Chat Shell */}
      <div className="flex min-h-[480px] flex-col overflow-hidden rounded-[28px] border border-cream-border bg-cream-card shadow-card">
        {/* Veg / Non-Veg Exploration Mode Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-cream-border bg-cream/60 px-5 py-3">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-charcoal-muted">
              Food mode
            </span>
            <div
              role="group"
              aria-label="Genie food exploration mode"
              className="inline-flex items-center rounded-full border border-cream-border bg-white p-0.5 shadow-sm"
            >
              <button
                type="button"
                aria-pressed={chatExploreMode === 'veg'}
                onClick={() => setChatExploreMode('veg')}
                className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                  chatExploreMode === 'veg'
                    ? 'bg-emerald-700 text-white shadow-sm'
                    : 'text-charcoal-soft hover:text-charcoal'
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full border ${
                    chatExploreMode === 'veg'
                      ? 'border-white/80 bg-emerald-300'
                      : 'border-emerald-700 bg-emerald-600'
                  }`}
                />
                Veg
              </button>
              <button
                type="button"
                aria-pressed={chatExploreMode === 'nonveg'}
                onClick={() => setChatExploreMode('nonveg')}
                className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                  chatExploreMode === 'nonveg'
                    ? 'bg-orange-brand text-white shadow-sm'
                    : 'text-charcoal-soft hover:text-charcoal'
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full border ${
                    chatExploreMode === 'nonveg'
                      ? 'border-white/80 bg-amber-200'
                      : 'border-rose-700 bg-rose-600'
                  }`}
                />
                Non-Veg
              </button>
            </div>
          </div>
          <p className="text-[11px] text-charcoal-muted">
            {chatExploreMode === 'veg'
              ? 'Exploring vegetarian dishes (cart & saved profile unchanged).'
              : 'Exploring all dishes including non-veg (cart & saved profile unchanged).'}
          </p>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5 sm:p-7">
          {chatMessages.map((msg) => {
            const isUser = msg.role === 'user';
            const suggested: Dish[] =
              msg.suggestedDishes && msg.suggestedDishes.length > 0
                ? msg.suggestedDishes
                : (msg.suggestedDishIds ?? [])
                    .map(
                      (id) =>
                        dishes.find((d) => d.id === id) ?? DISHES.find((d) => d.id === id),
                    )
                    .filter((d): d is Dish => Boolean(d));

            return (
              <div
                key={msg.id}
                className={`flex items-start gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}
              >
                {!isUser && (
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-forest text-gold shadow-sm">
                    <Sparkles className="h-4 w-4" />
                  </div>
                )}

                <div className="max-w-[85%] space-y-3 sm:max-w-[78%]">
                  <div
                    className={`whitespace-pre-line rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      isUser
                        ? 'rounded-tr-sm bg-orange-brand text-white shadow-sm'
                        : 'rounded-tl-sm border border-cream-border bg-white text-charcoal'
                    }`}
                  >
                    {msg.content}
                    {msg.mode && (
                      <span className="mt-2 block text-[10px] font-semibold uppercase tracking-[0.08em] text-charcoal-muted">
                        {msg.agentReady ? 'AI Agent' : 'Deterministic MCP'}
                      </span>
                    )}
                  </div>

                  {msg.safetyNotes && msg.safetyNotes.length > 0 && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2 text-[11px] text-amber-900">
                      {msg.safetyNotes.join(' · ')}
                    </div>
                  )}

                  {msg.pendingModeSwitch && (
                    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-orange-brand/30 bg-orange-brand/5 px-3.5 py-2.5">
                      <span className="text-[11px] font-medium text-charcoal-soft">
                        Switch mode to{' '}
                        <strong className="font-semibold text-charcoal">
                          {msg.pendingModeSwitch.target_mode === 'nonveg' ? 'Non-Veg' : 'Veg'}
                        </strong>
                        ?
                      </span>
                      <button
                        type="button"
                        disabled={isSendingChat}
                        onClick={() =>
                          void sendChatMessage(
                            msg.pendingModeSwitch?.target_mode === 'nonveg'
                              ? 'Yes, switch to Non-Veg'
                              : 'Yes, switch to Veg',
                          )
                        }
                        className="rounded-full bg-orange-brand px-3 py-1 text-[11px] font-semibold text-white transition hover:bg-orange-hover disabled:opacity-50"
                      >
                        Yes, switch
                      </button>
                      <button
                        type="button"
                        disabled={isSendingChat}
                        onClick={() => void sendChatMessage('No, keep current mode')}
                        className="rounded-full border border-cream-border bg-white px-3 py-1 text-[11px] font-semibold text-charcoal-soft transition hover:border-charcoal-muted disabled:opacity-50"
                      >
                        Not now
                      </button>
                    </div>
                  )}

                  {!msg.pendingModeSwitch &&
                    msg.clarifyingQuestions &&
                    msg.clarifyingQuestions.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {msg.clarifyingQuestions.map((q) => (
                        <button
                          key={q}
                          type="button"
                          disabled={isSendingChat}
                          onClick={() => void sendChatMessage(q)}
                          className="rounded-full border border-cream-border bg-white px-3 py-1 text-[11px] font-medium text-charcoal-soft transition hover:border-orange-brand/50 hover:text-orange-brand disabled:opacity-50"
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  )}

                  {suggested.length > 0 && (
                    <div className="grid gap-3 sm:grid-cols-2">
                      {suggested.map((dish) => (
                        <div
                          key={dish.id}
                          className="flex items-center gap-3 rounded-2xl border border-cream-border bg-white p-2.5 shadow-sm"
                        >
                          <img
                            src={dish.image}
                            alt={dish.name}
                            className="h-14 w-14 shrink-0 rounded-xl object-cover"
                          />
                          <div className="min-w-0 flex-1">
                            <p className="line-clamp-2 font-serif text-sm font-semibold leading-snug text-charcoal">
                              {dish.name}
                            </p>
                            <p className="truncate text-[11px] text-charcoal-muted">
                              {dish.restaurantName}
                            </p>
                            <p className="mt-0.5 text-xs font-bold text-charcoal">
                              {formatINR(dish.price)}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              activeRecipient
                                ? void addDishForRecipient(dish, activeRecipient.id)
                                : void addToCart(dish)
                            }
                            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-orange-brand text-white transition hover:bg-orange-hover"
                            aria-label={
                              activeRecipient
                                ? `Add ${dish.name} for ${activeRecipient.name}`
                                : `Add ${dish.name} to cart`
                            }
                          >
                            <Plus className="h-4 w-4" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {msg.disclaimer && (
                    <p className="px-1 text-[11px] text-charcoal-muted">{msg.disclaimer}</p>
                  )}
                </div>
              </div>
            );
          })}
          {isSendingChat && (
            <div className="flex items-start gap-3 justify-start">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-forest text-gold shadow-sm">
                <Sparkles className="h-4 w-4" />
              </div>
              <div className="rounded-2xl rounded-tl-sm border border-cream-border bg-white px-4 py-3 text-sm text-charcoal-muted">
                Genie is searching the live menu...
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        {/* Suggested prompts */}
        <div className="border-t border-cream-border/70 bg-cream/60 px-5 py-3">
          <div className="flex gap-2 overflow-x-auto pb-0.5 no-scrollbar">
            {SUGGESTED_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                disabled={isSendingChat}
                onClick={() => void sendChatMessage(prompt)}
                className="shrink-0 rounded-full border border-cream-border bg-white px-3.5 py-1.5 text-xs font-medium text-charcoal-soft transition hover:border-orange-brand/50 hover:text-orange-brand disabled:opacity-50"
              >
                {prompt}
              </button>
            ))}
          </div>
        </div>

        {/* Input */}
        <form
          onSubmit={handleSubmit}
          className="flex items-center gap-3 border-t border-cream-border bg-white p-4"
        >
          <input
            type="text"
            value={input}
            disabled={isSendingChat}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask Genie for a mood, spice level, or budget..."
            className="flex-1 rounded-full border border-cream-border bg-cream px-5 py-3 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-orange-brand/15 disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={!input.trim() || isSendingChat}
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-orange-brand text-white shadow-pill transition hover:bg-orange-hover disabled:cursor-not-allowed disabled:opacity-45"
            aria-label="Send message"
          >
            <Send className="h-4 w-4" />
          </button>
        </form>
      </div>
    </div>
  );
}
