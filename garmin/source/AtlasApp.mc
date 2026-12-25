// Atlas sur la montre Garmin : questions toutes prêtes (ou écrites), réponse envoyée
// par l'appli Atlas du téléphone (via Garmin Connect, en Bluetooth).
import Toybox.Application;
import Toybox.Communications;
import Toybox.Lang;
import Toybox.WatchUi;

var gAnswer = null;          // écran de réponse affiché (AnswerView) ou null

class AtlasApp extends Application.AppBase {
    var presets = ["Quelle heure est-il ?", "Quel temps fait-il ?", "Mon agenda aujourd'hui",
                   "Mes derniers mails", "Lance ma musique", "Raconte-moi une blague"];

    function initialize() {
        AppBase.initialize();
    }

    function onStart(state) {
        var saved = Application.Storage.getValue("presets");
        if (saved instanceof Array && saved.size() > 0) {
            presets = saved;
        }
        Communications.registerForPhoneAppMessages(method(:onPhone));
        // Le téléphone répond avec la liste de questions à jour (gardée pour la prochaine fois)
        Communications.transmit({"hello" => 1}, null, new AtlasConnection(false));
    }

    function getInitialView() {
        return [buildMenu(), new MainMenuDelegate()];
    }

    function buildMenu() {
        var menu = new WatchUi.Menu2({:title => "Atlas"});
        if (WatchUi has :TextPicker) {
            menu.addItem(new WatchUi.MenuItem("Écrire une question", null, :write, {}));
        }
        for (var i = 0; i < presets.size(); i++) {
            menu.addItem(new WatchUi.MenuItem(presets[i], null, i, {}));
        }
        return menu;
    }

    function onPhone(msg) {
        var data = msg.data;
        if (!(data instanceof Dictionary)) {
            return;
        }
        if (data.hasKey("presets") && data["presets"] instanceof Array) {
            Application.Storage.setValue("presets", data["presets"]);
        }
        if (data.hasKey("a") && gAnswer != null) {
            gAnswer.setText(data["a"].toString());
        }
    }
}

// Envoie une question au téléphone et ouvre l'écran de réponse
function askAtlas(text) {
    gAnswer = new AnswerView("Atlas réfléchit…\n\n" + text);
    WatchUi.pushView(gAnswer, new AnswerDelegate(), WatchUi.SLIDE_LEFT);
    Communications.transmit({"q" => text}, null, new AtlasConnection(true));
}

class AtlasConnection extends Communications.ConnectionListener {
    var showErrors;

    function initialize(errors) {
        ConnectionListener.initialize();
        showErrors = errors;
    }

    function onComplete() {
    }

    function onError() {
        if (showErrors && gAnswer != null) {
            gAnswer.setText("Téléphone injoignable.\n\nVérifie le Bluetooth et ouvre l'appli Atlas sur le téléphone.");
        }
    }
}

class MainMenuDelegate extends WatchUi.Menu2InputDelegate {
    function initialize() {
        Menu2InputDelegate.initialize();
    }

    function onSelect(item) {
        var id = item.getId();
        if (id == :write) {
            WatchUi.pushView(new WatchUi.TextPicker(""), new QuestionPickerDelegate(), WatchUi.SLIDE_LEFT);
        } else {
            askAtlas(item.getLabel());
        }
    }

    function onBack() {
        WatchUi.popView(WatchUi.SLIDE_RIGHT);
    }
}

class QuestionPickerDelegate extends WatchUi.TextPickerDelegate {
    function initialize() {
        TextPickerDelegate.initialize();
    }

    function onTextEntered(text, changed) {
        if (text != null && text.length() > 0) {
            askAtlas(text);
        }
        return true;
    }

    function onCancel() {
        return true;
    }
}
