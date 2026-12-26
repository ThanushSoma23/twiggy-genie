import { ArrowRight, Sparkles, Sun } from 'lucide-react';
import { Link } from 'react-router-dom';
import { DishCard } from '../components/common/DishCard';
import { RestaurantCard } from '../components/common/RestaurantCard';
import { HeroCarousel } from '../components/home/HeroCarousel';
import { useAppState } from '../context/AppContext';
import { CUISINES } from '../data/mockData';
import { pickCuisineImage } from '../services/apiClient';

function formatTodayLabel(): string {
  return new Date()
    .toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })
    .toUpperCase();
}

function SectionHeading({
  eyebrow,
  title,
  actionLabel,
  actionTo,
}: {
  eyebrow?: string;
  title: string;
  actionLabel?: string;
  actionTo?: string;
}) {
  return (
    <div className="mb-5 flex items-end justify-between gap-4">
      <div>
        {eyebrow && (
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            {eyebrow}
          </p>
        )}
        <h2 className="font-serif text-[26px] font-semibold tracking-[-0.02em] text-charcoal sm:text-[30px]">
          {title}
        </h2>
      </div>
      {actionLabel && actionTo && (
        <Link
          to={actionTo}
          className="inline-flex shrink-0 items-center gap-1.5 text-sm font-semibold text-orange-brand transition hover:gap-2"
        >
          {actionLabel}
          <ArrowRight className="h-4 w-4" />
        </Link>
      )}
    </div>
  );
}

export function HomePage() {
  const {
    isBackendConnected,
    restaurants,
    dishes,
    availableCuisines,
    isLoadingCatalog,
    catalogError,
  } = useAppState();

  const cuisineCards = isBackendConnected && availableCuisines.length > 0
    ? availableCuisines.slice(0, 6).map((name) => {
        const match = CUISINES.find((c) => c.name.toLowerCase() === name.toLowerCase());
        return {
          id: match?.id ?? name.toLowerCase().replace(/\s+/g, '-'),
          name,
          subtitle: match?.subtitle ?? `${name} favourites`,
          image: match?.image ?? pickCuisineImage(name, name),
        };
      })
    : CUISINES;

  const popularNearYou = isBackendConnected
    ? dishes.slice(0, 4)
    : dishes.filter((d) => d.isPopular).slice(0, 4);
  const topRestaurants = [...restaurants].sort((a, b) => b.rating - a.rating).slice(0, 3);
  const recommended = isBackendConnected
    ? dishes.slice(4, 8)
    : dishes.filter((d) => d.isRecommended).slice(0, 4);
  const todaysCravings = isBackendConnected
    ? dishes.slice(8, 12)
    : dishes.filter((d) => d.isTodayCraving).slice(0, 4);
  const recentlyAdded = isBackendConnected
    ? dishes.slice(12, 16)
    : dishes.filter((d) => d.isRecentlyAdded).slice(0, 4);

  return (
    <div className="space-y-12 pb-6">
      {/* Top editorial introduction (matches reference screenshot) */}
      <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="mb-2.5 inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-orange-brand">
            <span className="h-1.5 w-1.5 rounded-full bg-orange-brand" />
            A little magic, every meal
          </p>
          <h1 className="font-serif text-[40px] font-bold leading-[1.06] tracking-[-0.025em] text-charcoal sm:text-[50px] lg:text-[56px]">
            Good food. <span className="italic text-orange-brand">Good mood.</span>
          </h1>
          <p className="mt-2.5 text-[15px] text-charcoal-soft">
            Discover something wonderful to eat today.
          </p>
        </div>

        <div className="inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-charcoal-muted">
          <span>{formatTodayLabel()}</span>
          <Sun className="h-4 w-4 fill-gold text-gold" />
        </div>
      </section>

      {/* Hero Carousel */}
      <HeroCarousel />

      {catalogError && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700">
          {catalogError}
        </div>
      )}

      {isLoadingCatalog && dishes.length === 0 && (
        <div className="rounded-2xl border border-cream-border bg-cream-card px-5 py-6 text-center text-sm text-charcoal-soft shadow-card">
          Loading live menus from Twiggy Genie backend...
        </div>
      )}

      {/* Popular near you */}
      <section>
        <SectionHeading
          eyebrow="Local favourites"
          title="Popular near you"
          actionLabel="View all"
          actionTo="/explore"
        />
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {popularNearYou.map((dish) => (
            <DishCard key={dish.id} dish={dish} />
          ))}
        </div>
      </section>

      {/* Explore by cuisine */}
      <section>
        <SectionHeading
          eyebrow="Regional traditions"
          title="Explore by cuisine"
          actionLabel="See menu"
          actionTo="/explore"
        />
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {cuisineCards.map((cuisine) => (
            <Link
              key={cuisine.id}
              to={`/explore?cuisine=${encodeURIComponent(cuisine.name)}`}
              className="group overflow-hidden rounded-2xl border border-cream-border bg-cream-card p-2.5 text-center shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-orange-brand/40 hover:shadow-card-hover"
            >
              <div className="aspect-square overflow-hidden rounded-xl bg-cream-deep">
                <img
                  src={cuisine.image}
                  alt={cuisine.name}
                  loading="lazy"
                  className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-105"
                />
              </div>
              <p className="mt-3 font-serif text-[15px] font-semibold text-charcoal transition group-hover:text-orange-brand">
                {cuisine.name}
              </p>
              <p className="text-[11px] text-charcoal-muted">{cuisine.subtitle}</p>
            </Link>
          ))}
        </div>
      </section>

      {/* Top-rated restaurants */}
      <section>
        <SectionHeading
          eyebrow="Curated kitchens"
          title="Top-rated restaurants"
          actionLabel="All restaurants"
          actionTo="/restaurants"
        />
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {topRestaurants.map((restaurant) => (
            <RestaurantCard key={restaurant.id} restaurant={restaurant} />
          ))}
        </div>
      </section>

      {/* Recommended dishes */}
      <section>
        <SectionHeading
          eyebrow="Chef's table"
          title="Recommended dishes"
          actionLabel="Explore all"
          actionTo="/explore"
        />
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {recommended.map((dish) => (
            <DishCard key={dish.id} dish={dish} />
          ))}
        </div>
      </section>

      {/* Subtle Genie AI Editorial Banner */}
      <section className="flex flex-col items-start justify-between gap-6 rounded-3xl border border-cream-border bg-[#F7EBDC] p-7 sm:flex-row sm:items-center sm:p-9">
        <div className="max-w-xl">
          <p className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            <Sparkles className="h-3.5 w-3.5" />
            Genie AI Assistant
          </p>
          <h2 className="mt-2 font-serif text-[26px] font-semibold leading-tight text-charcoal sm:text-[32px]">
            Not sure what to order <span className="italic text-forest">tonight?</span>
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-charcoal-soft">
            Tell Genie your spice preference, dietary needs, or budget — and discover dishes
            curated just for your mood.
          </p>
        </div>
        <Link
          to="/genie"
          className="inline-flex shrink-0 items-center gap-2 rounded-full bg-forest px-6 py-3 text-sm font-semibold text-cream shadow-sm transition hover:bg-forest-light"
        >
          <Sparkles className="h-4 w-4 text-gold" />
          Ask Genie
        </Link>
      </section>

      {/* Today's cravings */}
      <section>
        <SectionHeading
          eyebrow="Comfort & warmth"
          title="Today's cravings"
          actionLabel="Discover more"
          actionTo="/explore"
        />
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {todaysCravings.map((dish) => (
            <DishCard key={dish.id} dish={dish} />
          ))}
        </div>
      </section>

      {/* Recently added dishes */}
      <section>
        <SectionHeading
          eyebrow="Fresh on the menu"
          title="Recently added dishes"
          actionLabel="Browse full menu"
          actionTo="/explore"
        />
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {recentlyAdded.map((dish) => (
            <DishCard key={dish.id} dish={dish} compact />
          ))}
        </div>
      </section>
    </div>
  );
}
