const test = require("node:test");
const assert = require("node:assert/strict");

require("../lib/dom-parser.js");

const { imageUrlFromCard } = globalThis.MessiDomParser;

test("picture wrappers resolve to the WebP source instead of a null image URL", () => {
  const source = {
    getAttribute(name) {
      return name === "srcset"
        ? "/media/messi-shirt.webp 1x, /media/messi-shirt@2x.webp 2x"
        : null;
    }
  };
  const image = {
    getAttribute(name) {
      return name === "src" ? "/media/messi-shirt.png" : null;
    }
  };
  const card = {
    querySelector(selector) {
      if (selector.startsWith("picture.product-image-photo source")) return source;
      if (selector.startsWith("img.product-image-photo")) return image;
      return null;
    }
  };

  assert.equal(
    imageUrlFromCard(card, "https://www.icons.com/players/lionel-messi.html"),
    "https://www.icons.com/media/messi-shirt.webp"
  );
});

test("image parsing falls back to the actual img src when no picture source exists", () => {
  const image = {
    getAttribute(name) {
      return name === "src" ? "/media/messi-shirt.png" : null;
    }
  };
  const card = {
    querySelector(selector) {
      if (selector.startsWith("img.product-image-photo")) return image;
      return null;
    }
  };

  assert.equal(
    imageUrlFromCard(card, "https://www.icons.com/players/lionel-messi.html"),
    "https://www.icons.com/media/messi-shirt.png"
  );
});
