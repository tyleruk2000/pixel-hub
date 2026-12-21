# Tidevale’s local Gazette editor

In **Applications → Tidevale**, choose **Gazette** or **Alternate** to see the paper. **Local AI editor** is off by default. To try it, run Ollama on the same machine as the hub with [Qwen3 0.6B](https://ollama.com/library/qwen3:0.6b) or [Qwen3 1.7B](https://ollama.com/library/qwen3:1.7b) installed. Select that model in Tidevale and save. PixelHub never installs or downloads a model. In a container, the loopback address belongs to the container.

This is the standard e-paper edition with the editor off. The AI marker appears only when a local model selects a headline.

![The Valley Gazette reporting the founding of the village in the standard SIM edition](../tests/golden/valley_gazette_792x272.png)

The local model selects a lead and a possible second headline from choices based on the fictional day’s events. Tidevale pairs each selection with the matching sentence from its chronicle. For example, **A new partnership** can accompany a recorded announcement that two residents became partners. The model receives only fixed wording options, with all names and locations kept out of its prompt.

**AI** marks an edited issue. **SIM** identifies the fictional world on either edition. Small displays may only have room for the lead headline. The complete selection is available in the app’s `edition` state alongside the original `gazette` history.

The editor runs in the background once per local world day while Tidevale is active. Shared screens reuse the issue. An unavailable model, timeout or rejected answer leaves the original Gazette in place. The next attempt is on the next world day. The `gazette_ai` state shows `off`, `pending`, `edited` or `fallback`.

See [local data handling](data-sources.md#tidevale-gazette) for the request limits. The separate weather option still uses Open-Meteo when enabled.
