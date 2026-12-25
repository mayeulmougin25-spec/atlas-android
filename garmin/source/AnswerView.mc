// Écran de réponse : texte découpé en lignes, qu'on fait défiler (boutons haut/bas ou glisser)
import Toybox.Graphics;
import Toybox.Lang;
import Toybox.WatchUi;

class AnswerView extends WatchUi.View {
    var text;
    var lines = null;
    var first = 0;           // première ligne affichée
    var perPage = 1;

    function initialize(t) {
        View.initialize();
        text = t;
    }

    function setText(t) {
        text = t;
        lines = null;
        first = 0;
        WatchUi.requestUpdate();
    }

    function scroll(delta) {
        if (lines == null) {
            return;
        }
        var maxFirst = lines.size() - perPage;
        if (maxFirst < 0) {
            maxFirst = 0;
        }
        first += delta;
        if (first > maxFirst) {
            first = maxFirst;
        }
        if (first < 0) {
            first = 0;
        }
        WatchUi.requestUpdate();
    }

    function onUpdate(dc) {
        var w = dc.getWidth();
        var h = dc.getHeight();
        var font = Graphics.FONT_XTINY;
        var lh = dc.getFontHeight(font);
        var top = h * 18 / 100;
        var bottom = h * 82 / 100;
        perPage = (bottom - top) / lh;
        if (lines == null) {
            lines = wrap(dc, text, font, w * 78 / 100);
        }
        dc.setColor(Graphics.COLOR_BLACK, Graphics.COLOR_BLACK);
        dc.clear();
        dc.setColor(0x38BDF8, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, h * 6 / 100, Graphics.FONT_XTINY, "ATLAS", Graphics.TEXT_JUSTIFY_CENTER);
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
        var y = top;
        for (var i = first; i < lines.size() && i < first + perPage; i++) {
            dc.drawText(w / 2, y, font, lines[i], Graphics.TEXT_JUSTIFY_CENTER);
            y += lh;
        }
        // Petites flèches quand il reste du texte au-dessus ou en dessous
        dc.setColor(0x38BDF8, Graphics.COLOR_TRANSPARENT);
        if (first > 0) {
            dc.fillPolygon([[w / 2 - 8, top - 6], [w / 2 + 8, top - 6], [w / 2, top - 14]]);
        }
        if (first + perPage < lines.size()) {
            dc.fillPolygon([[w / 2 - 8, bottom + 4], [w / 2 + 8, bottom + 4], [w / 2, bottom + 12]]);
        }
    }
}

// Découpe le texte en lignes qui tiennent dans la largeur donnée
function wrap(dc, text, font, width) {
    var out = [];
    var paragraphs = splitText(text, "\n");
    for (var p = 0; p < paragraphs.size(); p++) {
        var words = splitText(paragraphs[p], " ");
        var line = "";
        for (var i = 0; i < words.size(); i++) {
            var word = words[i];
            var test = line.length() == 0 ? word : line + " " + word;
            if (line.length() > 0 && dc.getTextWidthInPixels(test, font) > width) {
                out.add(line);
                line = word;
            } else {
                line = test;
            }
        }
        out.add(line);
    }
    return out;
}

function splitText(s, sep) {
    var parts = [];
    var rest = s;
    var i = rest.find(sep);
    while (i != null) {
        parts.add(rest.substring(0, i));
        rest = rest.substring(i + sep.length(), rest.length());
        i = rest.find(sep);
    }
    parts.add(rest);
    return parts;
}

class AnswerDelegate extends WatchUi.BehaviorDelegate {
    function initialize() {
        BehaviorDelegate.initialize();
    }

    function onNextPage() {
        if (gAnswer != null) {
            gAnswer.scroll(3);
        }
        return true;
    }

    function onPreviousPage() {
        if (gAnswer != null) {
            gAnswer.scroll(-3);
        }
        return true;
    }

    function onBack() {
        gAnswer = null;
        WatchUi.popView(WatchUi.SLIDE_RIGHT);
        return true;
    }
}
