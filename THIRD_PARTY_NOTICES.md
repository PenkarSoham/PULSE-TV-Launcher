# Third-party notices

## Inter typeface

Files in `remote/www/fonts/`. Copyright 2016 The Inter Project Authors. SIL Open Font License 1.1; the full text is in [remote/www/fonts/OFL.txt](remote/www/fonts/OFL.txt).

## Lucide icons

Icon shapes in `remote/www/icons.js` are adapted from [Lucide](https://lucide.dev/).

```
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors 2022.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

Portions derived from Feather:

```
The MIT License (MIT)

Copyright (c) 2013-2022 Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

## Natural voices (downloaded on request, not included)

The agent's offline voices run on [Piper](https://github.com/rhasspy/piper) (MIT licence, installed from `requirements.txt`). The voice
models themselves are **not part of PULSE**: they are downloaded from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
when you choose them in Settings, and each has its own licence, shown on its model card there.

- Male, "Ryan" (`en_US-ryan-medium`): trained on RyanSpeech, **CC BY-NC-SA 4.0 (non-commercial use only)**.
- Female, "Lessac" (`en_US-lessac-medium`): trained on the Blizzard 2013 Lessac data, under that dataset's own licence.

Both are fine for a personal TV. If you build a product from PULSE, replace them with voices whose licence allows it.
Online voices (Microsoft Edge, through the `edge-tts` package) are a separate, optional choice.
