# ShelfVoice brand

**Name:** ShelfVoice. "Shelf" stands for FMCG products (food and home care); "Voice" stands for the consumer feedback recorded in the field.
**Tagline:** Consumer feedback, captured in the field.

## Logo

A white speech bubble (the consumer's voice) with a sound wave, resting on an amber shelf (the product). It sits on a navy tile.

| Colour | Hex | Use |
|---|---|---|
| Navy | `#001D39` | tile (dark end), header, text |
| Brand blue | `#0A4174` | tile (light end), buttons, sound wave, "Voice" on light backgrounds |
| Amber | `#F5A623` | shelf, centre bar, "Voice" on dark backgrounds |
| White | `#FFFFFF` | speech bubble |

The wordmark is set in Bricolage Grotesque ExtraBold, and the tagline in Figtree SemiBold. Both are the app's own fonts.

## Files

| Folder | What |
|---|---|
| `source/` | SVG masters: the logo mark, a simplified mark for favicons, a full-square mark for the stores and iOS, the Android adaptive foreground and monochrome layers, both lockups, and the Play Store feature graphic |
| `export/` | PNGs: mark 512/1024, and the lockups for light and dark backgrounds |
| `store/google-play/` | `app-icon-512.png` (512×512, 32-bit) and `feature-graphic-1024x500.png` |
| `store/app-store/` | `app-icon-1024.png` (1024×1024, no transparency) |

## Where the logo is used

| Platform | Files |
|---|---|
| Web | `frontend/public/`: `logo.svg`, `favicon.svg`, `favicon-16.png`, `favicon-32.png`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png` |
| Mobile app | `mobile/assets/logo.png` |
| Android | `mipmap-*/ic_launcher.png` (legacy icon), `ic_launcher_foreground.png`, `ic_launcher_monochrome.png`, and the adaptive icon in `mipmap-anydpi-v26/ic_launcher.xml` (background `#0A4174`) |
| iOS | `Runner/Assets.xcassets/AppIcon.appiconset/*` |

## App identity

| Item | Value |
|---|---|
| Android application ID | `com.ioneit.shelfvoice` |
| iOS bundle ID | `com.ioneit.shelfvoice` |
| Display name | ShelfVoice (Android label, iOS display name, web title and manifest) |

The application ID can't be changed after the first Play Store release.
