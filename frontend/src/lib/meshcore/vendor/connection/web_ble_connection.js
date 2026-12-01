// Vendored from @liamcottle/meshcore.js 1.15.1 (MIT, Copyright (c) 2025-2026 Liam Cottle).
// https://github.com/meshcore-dev/meshcore.js — see LICENSE in this folder.
// Only the Web Bluetooth companion path is vendored, so the build needs neither
// serialport nor @noble/curves. Local changes are marked "shadowbroker:".

import Constants from "../constants.js";
import Connection from "./connection.js";

class WebBleConnection extends Connection {

    constructor(bleDevice) {
        super();
        this.bleDevice = bleDevice;
        this.gattServer = null;
        this.rxCharacteristic = null;
        this.txCharacteristic = null;
        this.init();
    }

    static async open() {

        // ensure browser supports web bluetooth
        // shadowbroker: throw instead of alert() so the panel can explain it.
        if(!navigator.bluetooth){
            throw new Error("Web Bluetooth is not supported in this browser");
        }

        // ask user to select device
        const device = await navigator.bluetooth.requestDevice({
            filters: [
                {
                    services: [
                        Constants.Ble.ServiceUuid.toLowerCase(),
                    ],
                },
            ],
        });

        // make sure user selected a device
        if(!device){
            return null;
        }

        return new WebBleConnection(device);

    }

    // shadowbroker: reconnect to an already chosen device without the picker.
    static fromDevice(device) {
        return new WebBleConnection(device);
    }

    async init() {
        // shadowbroker: report setup failures as an event instead of an
        // unhandled rejection, so the client can retry.
        try {
            await this._init();
        } catch(e) {
            this.emit("connect_error", e);
        }
    }

    async _init() {

        // listen for ble disconnect
        // shadowbroker: keep the handler so dispose() can remove it; the same
        // device object is reused across reconnects.
        this._onGattDisconnected = () => {
            this.onDisconnected();
        };
        this.bleDevice.addEventListener("gattserverdisconnected", this._onGattDisconnected);

        // connect to gatt server
        this.gattServer = await this.bleDevice.gatt.connect();

        // find service
        const service = await this.gattServer.getPrimaryService(Constants.Ble.ServiceUuid.toLowerCase());
        const characteristics = await service.getCharacteristics();

        // find rx characteristic (we write to this one, it's where the radio reads from)
        this.rxCharacteristic = characteristics.find((characteristic) => {
            return characteristic.uuid.toLowerCase() === Constants.Ble.CharacteristicUuidRx.toLowerCase();
        });

        // find tx characteristic (we read this one, it's where the radio writes to)
        this.txCharacteristic = characteristics.find((characteristic) => {
            return characteristic.uuid.toLowerCase() === Constants.Ble.CharacteristicUuidTx.toLowerCase();
        });

        // listen for frames from transmitted to us from the ble device
        await this.txCharacteristic.startNotifications();
        this.txCharacteristic.addEventListener('characteristicvaluechanged', (event) => {
            const frame = new Uint8Array(event.target.value.buffer);
            this.onFrameReceived(frame);
        });

        // fire connected event
        await this.onConnected();

    }

    async close() {
        try {
            this.gattServer?.disconnect();
            this.gattServer = null;
        } catch(e) {
            // ignore error when disconnecting
        }
    }

    // shadowbroker: stop listening to the shared device before a reconnect.
    dispose() {
        if (this._onGattDisconnected) {
            this.bleDevice.removeEventListener("gattserverdisconnected", this._onGattDisconnected);
            this._onGattDisconnected = null;
        }
    }

    async write(bytes) {
        // shadowbroker: queue writes; Web Bluetooth rejects overlapping GATT operations.
        const run = async () => this._writeNow(bytes);
        this._writeQueue = (this._writeQueue || Promise.resolve()).then(run, run);
        return this._writeQueue;
    }

    async _writeNow(bytes) {
        try {
            // fixme: NetworkError: GATT operation already in progress.
            // todo: implement mutex to prevent multiple writes when another write is in progress
            // we write to the rx characteristic, as that's where the radio reads from
            await this.rxCharacteristic.writeValue(bytes);
        } catch(e) {
            console.log("failed to write to ble device", e);
        }
    }

    async sendToRadioFrame(frame) {
        this.emit("tx", frame);
        await this.write(frame);
    }

}

export default WebBleConnection;
