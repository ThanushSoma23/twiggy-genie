/**
 * Separate metadata-to-image mapping for Twiggy Genie.
 * State/region names are stored STRICTLY as metadata — never rendered inside photographs.
 *
 * Asset statuses:
 * - 'uploaded': User-provided original high-resolution photograph.
 * - 'sourced':  Verified individual Wikimedia/Wikipedia photograph saved locally.
 * - 'pending':  Not yet sourced/generated (image-generator returned HTTP 503; collage NOT cropped).
 */

export type AssetStatus = 'uploaded' | 'sourced' | 'pending';

export interface DishImageEntry {
  dishId: string;
  dishName: string;
  stateOrRegion: string;
  imagePath: string | null;
  status: AssetStatus;
  source: string;
}

/** Unique, non-repeating photographs assigned to all 18 active app dishes (D0001–D0018). */
export const APP_DISH_IMAGE_CATALOG: Record<string, DishImageEntry> = {
  D0001: {
    dishId: 'D0001',
    dishName: 'Grand Kerala Sadya Feast',
    stateOrRegion: 'Kerala',
    imagePath: '/images/sadya-feast.jpg',
    status: 'uploaded',
    source: 'User uploaded original photograph',
  },
  D0002: {
    dishId: 'D0002',
    dishName: 'Sattvic Jain Leaf Meal',
    stateOrRegion: 'Kerala',
    imagePath: '/images/dishes/sattvic-jain-leaf-meal.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Sadya)',
  },
  D0003: {
    dishId: 'D0003',
    dishName: 'Spicy Malabar Sambar Rice',
    stateOrRegion: 'Tamil Nadu / Kerala',
    imagePath: '/images/dishes/malabar-sambar-rice.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Sambar)',
  },
  D0004: {
    dishId: 'D0004',
    dishName: 'Coconut Avial & Red Rice',
    stateOrRegion: 'Kerala',
    imagePath: '/images/dishes/coconut-avial-red-rice.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Avial)',
  },
  D0005: {
    dishId: 'D0005',
    dishName: 'Royal Dahi Puri Platter',
    stateOrRegion: 'Maharashtra',
    imagePath: '/images/dishes/royal-dahi-puri.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Sev/Dahi Puri)',
  },
  D0006: {
    dishId: 'D0006',
    dishName: 'Old Delhi Samosa Basket',
    stateOrRegion: 'Delhi',
    imagePath: '/images/dishes/old-delhi-samosa.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Samosa)',
  },
  D0007: {
    dishId: 'D0007',
    dishName: 'Loaded Papdi Chaat Tray',
    stateOrRegion: 'Delhi',
    imagePath: '/images/dishes/papdi-chaat-tray.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Papri chaat)',
  },
  D0008: {
    dishId: 'D0008',
    dishName: 'Fiery Masala Potato Fingers',
    stateOrRegion: 'Delhi / Uttarakhand',
    imagePath: '/images/dishes/masala-potato-fingers.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Alu chat)',
  },
  D0009: {
    dishId: 'D0009',
    dishName: 'Smoked Butter Chicken Handi',
    stateOrRegion: 'Punjab / Delhi',
    imagePath: '/images/dishes/butter-chicken-handi.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Butter chicken)',
  },
  D0010: {
    dishId: 'D0010',
    dishName: 'Saffron Chicken Dum Biryani',
    stateOrRegion: 'Telangana',
    imagePath: '/images/dishes/hyderabadi-dum-biryani.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Hyderabadi biryani)',
  },
  D0011: {
    dishId: 'D0011',
    dishName: 'Golden Dal Tadka & Garlic Naan',
    stateOrRegion: 'Punjab',
    imagePath: '/images/dishes/dal-tadka-garlic-naan.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Dal makhani)',
  },
  D0012: {
    dishId: 'D0012',
    dishName: 'Fiery Angara Chicken Curry',
    stateOrRegion: 'Tamil Nadu / Rajasthan',
    imagePath: '/images/dishes/angara-chicken-curry.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Chicken Chettinad)',
  },
  D0013: {
    dishId: 'D0013',
    dishName: 'Kottayam Mini Banana-Leaf Meal',
    stateOrRegion: 'Kerala',
    imagePath: '/images/dishes/kottayam-mini-meal.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Appam)',
  },
  D0014: {
    dishId: 'D0014',
    dishName: 'Tangy Tomato Rasam Bowl',
    stateOrRegion: 'Tamil Nadu',
    imagePath: '/images/dishes/tomato-rasam-bowl.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Rasam)',
  },
  D0015: {
    dishId: 'D0015',
    dishName: 'Festive Family North Indian Thali',
    stateOrRegion: 'North India',
    imagePath: '/images/dishes/festive-north-thali.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Thali)',
  },
  D0016: {
    dishId: 'D0016',
    dishName: 'Jain Royal Paneer Makhani',
    stateOrRegion: 'North India',
    imagePath: '/images/dishes/jain-paneer-makhani.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Paneer tikka masala)',
  },
  D0017: {
    dishId: 'D0017',
    dishName: 'Evening Chaat Tasting Box',
    stateOrRegion: 'Maharashtra',
    imagePath: '/images/dishes/evening-chaat-box.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Misal pav)',
  },
  D0018: {
    dishId: 'D0018',
    dishName: 'Pepper Egg Roast Puff',
    stateOrRegion: 'Kerala',
    imagePath: '/images/dishes/pepper-egg-roast-puff.jpg',
    status: 'sourced',
    source: 'Wikipedia / Wikimedia Commons (Curry puff)',
  },
};

/**
 * Full 56-dish inventory identified from the 28-state reference collage.
 * State names remain metadata only — never embedded in photography.
 */
export const REGIONAL_REFERENCE_CATALOG: DishImageEntry[] = [
  // 1. Andhra Pradesh
  { dishId: 'REF-01A', dishName: 'Gongura Mutton', stateOrRegion: 'Andhra Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-01B', dishName: 'Pesarattu', stateOrRegion: 'Andhra Pradesh', imagePath: '/images/dishes/pesarattu.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 2. Arunachal Pradesh
  { dishId: 'REF-02A', dishName: 'Apong (Rice Beer)', stateOrRegion: 'Arunachal Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-02B', dishName: 'Thukpa', stateOrRegion: 'Arunachal Pradesh', imagePath: '/images/dishes/thukpa.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 3. Assam
  { dishId: 'REF-03A', dishName: 'Khaar', stateOrRegion: 'Assam', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-03B', dishName: 'Pitha (Rice Cake)', stateOrRegion: 'Assam', imagePath: '/images/dishes/pitha.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 4. Bihar
  { dishId: 'REF-04A', dishName: 'Litti Chokha', stateOrRegion: 'Bihar', imagePath: '/images/dishes/litti-chokha.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-04B', dishName: 'Thekua', stateOrRegion: 'Bihar', imagePath: '/images/dishes/thekua.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 5. Chhattisgarh
  { dishId: 'REF-05A', dishName: 'Chila', stateOrRegion: 'Chhattisgarh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-05B', dishName: 'Faraa', stateOrRegion: 'Chhattisgarh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 6. Goa
  { dishId: 'REF-06A', dishName: 'Goan Fish Curry', stateOrRegion: 'Goa', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-06B', dishName: 'Bebinca', stateOrRegion: 'Goa', imagePath: '/images/dishes/bebinca.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 7. Gujarat
  { dishId: 'REF-07A', dishName: 'Dhokla', stateOrRegion: 'Gujarat', imagePath: '/images/dishes/dhokla.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-07B', dishName: 'Undhiyu', stateOrRegion: 'Gujarat', imagePath: '/images/dishes/undhiyu.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 8. Haryana
  { dishId: 'REF-08A', dishName: 'Bajra Khichdi', stateOrRegion: 'Haryana', imagePath: '/images/dishes/bajra-khichdi.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-08B', dishName: 'Kachri ki Sabzi', stateOrRegion: 'Haryana', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 9. Himachal Pradesh
  { dishId: 'REF-09A', dishName: 'Dham', stateOrRegion: 'Himachal Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-09B', dishName: 'Sidu', stateOrRegion: 'Himachal Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 10. Jharkhand
  { dishId: 'REF-10A', dishName: 'Dhuska', stateOrRegion: 'Jharkhand', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-10B', dishName: 'Rugra Curry', stateOrRegion: 'Jharkhand', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 11. Karnataka
  { dishId: 'REF-11A', dishName: 'Bisi Bele Bath', stateOrRegion: 'Karnataka', imagePath: '/images/dishes/bisi-bele-bath.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-11B', dishName: 'Mysore Pak', stateOrRegion: 'Karnataka', imagePath: '/images/dishes/mysore-pak.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 12. Kerala
  { dishId: 'REF-12A', dishName: 'Kerala Sadya', stateOrRegion: 'Kerala', imagePath: '/images/sadya-feast.jpg', status: 'uploaded', source: 'User uploaded original photograph' },
  { dishId: 'REF-12B', dishName: 'Appam with Vegetable Stew', stateOrRegion: 'Kerala', imagePath: '/images/dishes/kottayam-mini-meal.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons (Appam)' },
  // 13. Madhya Pradesh
  { dishId: 'REF-13A', dishName: 'Dal Bafla', stateOrRegion: 'Madhya Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-13B', dishName: 'Poha Jalebi', stateOrRegion: 'Madhya Pradesh', imagePath: '/images/dishes/poha-jalebi.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons (Jalebi)' },
  // 14. Maharashtra
  { dishId: 'REF-14A', dishName: 'Misal Pav', stateOrRegion: 'Maharashtra', imagePath: '/images/dishes/evening-chaat-box.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons (Misal pav)' },
  { dishId: 'REF-14B', dishName: 'Puran Poli', stateOrRegion: 'Maharashtra', imagePath: '/images/dishes/puran-poli.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 15. Manipur
  { dishId: 'REF-15A', dishName: 'Eromba', stateOrRegion: 'Manipur', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-15B', dishName: 'Chak-hao Kheer', stateOrRegion: 'Manipur', imagePath: '/images/dishes/chak-hao-kheer.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons (Kheer)' },
  // 16. Meghalaya
  { dishId: 'REF-16A', dishName: 'Jadoh', stateOrRegion: 'Meghalaya', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-16B', dishName: 'Dohneiong', stateOrRegion: 'Meghalaya', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 17. Mizoram
  { dishId: 'REF-17A', dishName: 'Bai', stateOrRegion: 'Mizoram', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-17B', dishName: 'Vawksa Rep', stateOrRegion: 'Mizoram', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 18. Nagaland
  { dishId: 'REF-18A', dishName: 'Smoked Pork with Axone', stateOrRegion: 'Nagaland', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-18B', dishName: 'Galho', stateOrRegion: 'Nagaland', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 19. Odisha
  { dishId: 'REF-19A', dishName: 'Dalma', stateOrRegion: 'Odisha', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-19B', dishName: 'Chhena Poda', stateOrRegion: 'Odisha', imagePath: null, status: 'pending', source: 'Rejected cooking-pot photo; pending clean plated photo' },
  // 20. Punjab
  { dishId: 'REF-20A', dishName: 'Chole Bhature', stateOrRegion: 'Punjab', imagePath: '/images/dishes/chole-bhature.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-20B', dishName: 'Sarson da Saag & Makki di Roti', stateOrRegion: 'Punjab', imagePath: '/images/dishes/sarson-da-saag.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 21. Rajasthan
  { dishId: 'REF-21A', dishName: 'Dal Baati Churma', stateOrRegion: 'Rajasthan', imagePath: '/images/dishes/dal-baati-churma.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-21B', dishName: 'Laal Maas', stateOrRegion: 'Rajasthan', imagePath: null, status: 'pending', source: 'Wikipedia thumbnail too small (200x256); pending HQ photo' },
  // 22. Sikkim
  { dishId: 'REF-22A', dishName: 'Phagshapa', stateOrRegion: 'Sikkim', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-22B', dishName: 'Momos', stateOrRegion: 'Sikkim', imagePath: '/images/dishes/momos.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 23. Tamil Nadu
  { dishId: 'REF-23A', dishName: 'Idli Sambar', stateOrRegion: 'Tamil Nadu', imagePath: '/images/dishes/idli-sambar.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-23B', dishName: 'Chettinad Chicken', stateOrRegion: 'Tamil Nadu', imagePath: '/images/dishes/chettinad-chicken.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  // 24. Telangana
  { dishId: 'REF-24A', dishName: 'Hyderabadi Biryani', stateOrRegion: 'Telangana', imagePath: '/images/dishes/hyderabadi-dum-biryani.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-24B', dishName: 'Pesarattu Upma', stateOrRegion: 'Telangana', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 25. Tripura
  { dishId: 'REF-25A', dishName: 'Mui Borok', stateOrRegion: 'Tripura', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-25B', dishName: 'Wahan Mosdeng', stateOrRegion: 'Tripura', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 26. Uttar Pradesh
  { dishId: 'REF-26A', dishName: 'Tehri', stateOrRegion: 'Uttar Pradesh', imagePath: '/images/dishes/tehri.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-26B', dishName: 'Bedmi Puri', stateOrRegion: 'Uttar Pradesh', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 27. Uttarakhand
  { dishId: 'REF-27A', dishName: 'Kafuli', stateOrRegion: 'Uttarakhand', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  { dishId: 'REF-27B', dishName: 'Aloo ke Gutke', stateOrRegion: 'Uttarakhand', imagePath: null, status: 'pending', source: 'Pending generation/sourcing' },
  // 28. West Bengal
  { dishId: 'REF-28A', dishName: 'Machher Jhol', stateOrRegion: 'West Bengal', imagePath: '/images/dishes/machher-jhol.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
  { dishId: 'REF-28B', dishName: 'Rasgulla', stateOrRegion: 'West Bengal', imagePath: '/images/dishes/rasgulla.jpg', status: 'sourced', source: 'Wikipedia / Wikimedia Commons' },
];
