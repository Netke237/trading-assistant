# Local web fonts

Self-hosted latin `.woff2` subsets loaded via `next/font/local` in `frontend/app/layout.tsx`.
Replacing `next/font/google` removes build-time network fetches from Google Fonts, which intermittently failed CI with `TypeError: Cannot read properties of null (reading '1')` in `next/font/dist/google/loader.js:122`.

All three families are licensed under the SIL Open Font License 1.1.

| File | Family / Weight | Bytes | SHA256 | Source |
|---|---|---:|---|---|
| `Sora-700-latin.woff2` | Sora v17 (700) | 15128 | `c3337a673c9bbbfe433091d3831714dd9a257951f16f41eb3fc650ec593cfac2` | `https://fonts.gstatic.com/s/sora/v17/xMQOuFFYT72X5wkB_18qmnndmSe1mU-NKQI.woff2` |
| `DMSans-400-600-latin.woff2` | DM Sans v17 (400–600) | 36932 | `9fea608a947e67020c33cad9a6fe3d60c54119dfb8cff87768a8117a15ed7543` | `https://fonts.gstatic.com/s/dmsans/v17/rP2Yp2ywxg089UriI5-g4vlH9VoD8Cmcqbu0-K4.woff2` |
| `JetBrainsMono-400-500-latin.woff2` | JetBrains Mono v24 (400–500) | 31432 | `83c005d49d8a6a50474c73a5a36ac0468076e9c4a29da7bdb14995d80560a5be` | `https://fonts.gstatic.com/s/jetbrainsmono/v24/tDbv2o-flEEny0FZhsfKu5WU4zr3E_BX0PnT8RD8yKwBNntkaToggR7BYRbKPxDcwg.woff2` |
