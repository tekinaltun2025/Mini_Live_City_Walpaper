import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

// Ince yukleyici: asil kod logic.js'te. Her enable()'da yeniden okunur, bu yuzden
// kod degisikligi icin cikis/giris gerekmez (gnome-extensions disable + enable yeter).
export default class MiniCityLoader extends Extension {
    enable() {
        this._on = true;
        import(`file://${this.path}/logic.js?v=${Date.now()}`).then(m => {
            if (!this._on) return;
            this._impl = new m.Impl(this.path);
            this._impl.enable();
        }).catch(e => console.error(`minicity: ${e.stack || e}`));
    }

    disable() {
        this._on = false;
        this._impl?.disable();
        this._impl = null;
    }
}
