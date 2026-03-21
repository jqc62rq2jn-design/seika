'use strict';

const cpkHandles = new Map();
const DIVA_MODULE_NAME = 'DivaMegaMix.exe';
const INTERNAL_RVAS = {
  resolveRequest: 0x007a0018,
  requestSetup: 0x007a45e8,
  requestBound: 0x007a361c,
  decoderResolve: 0x007ab324,
  payloadSetup: 0x007ab784,
};

function sendEvent(payload) {
  send(payload);
}

function ptrKey(value) {
  return value.toString();
}

function hexPtr(value) {
  if (value === null || value === undefined) {
    return null;
  }
  try {
    if (value.isNull && value.isNull()) {
      return null;
    }
    return value.toString();
  } catch (_error) {
    return null;
  }
}

function readUtf16(ptrValue) {
  if (ptrValue.isNull()) {
    return null;
  }
  try {
    return ptrValue.readUtf16String();
  } catch (_error) {
    return null;
  }
}

function readCString(ptrValue) {
  if (ptrValue.isNull()) {
    return null;
  }
  try {
    return ptrValue.readCString();
  } catch (_error) {
    return null;
  }
}

function readBytesHex(ptrValue, length) {
  if (ptrValue.isNull() || length <= 0) {
    return '';
  }
  try {
    const size = Math.min(length, 32);
    const bytes = ptrValue.readByteArray(size);
    return Array.from(new Uint8Array(bytes))
      .map((value) => value.toString(16).padStart(2, '0'))
      .join(' ');
  } catch (_error) {
    return '';
  }
}

function readU8(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readU8();
  } catch (_error) {
    return null;
  }
}

function readU32(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readU32();
  } catch (_error) {
    return null;
  }
}

function readS32(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readS32();
  } catch (_error) {
    return null;
  }
}

function readU64String(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readU64().toString();
  } catch (_error) {
    return null;
  }
}

function readS64String(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readS64().toString();
  } catch (_error) {
    return null;
  }
}

function readPointer(ptrValue, offset) {
  try {
    return ptrValue.add(offset).readPointer();
  } catch (_error) {
    return ptr('0');
  }
}

function readPointerString(ptrValue, offset) {
  return hexPtr(readPointer(ptrValue, offset));
}

function bestEffortString(ptrValue) {
  return readCString(ptrValue) || readUtf16(ptrValue);
}

function snapshotResolveResult(outPtr) {
  if (outPtr.isNull()) {
    return null;
  }
  return {
    primary0: readPointerString(outPtr, 0x00),
    primary8: readU64String(outPtr, 0x08),
    primary10: readU64String(outPtr, 0x10),
    primary18: readU64String(outPtr, 0x18),
    selected20: readPointerString(outPtr, 0x20),
    objectId28: readU32(outPtr, 0x28),
    altKind2c: readU32(outPtr, 0x2c),
    alternate30: readPointerString(outPtr, 0x30),
    alternate38: readPointerString(outPtr, 0x38),
    alternate40: readU64String(outPtr, 0x40),
  };
}

function snapshotRequest(requestPtr) {
  if (requestPtr.isNull()) {
    return null;
  }
  const rawInput = readPointer(requestPtr, 0x188);
  const normalized = readPointer(requestPtr, 0x198);
  const selectedBase = readPointer(requestPtr, 0x1b0);
  const locatorHandle = readPointer(requestPtr, 0x1c8);
  return {
    ptr: hexPtr(requestPtr),
    rawInput188: hexPtr(rawInput),
    rawInputText188: bestEffortString(rawInput),
    normalized198: hexPtr(normalized),
    normalizedText198: bestEffortString(normalized),
    arg1a0: readS32(requestPtr, 0x1a0),
    bound1a8Dec: readS64String(requestPtr, 0x1a8),
    bound1a8Hex: readPointerString(requestPtr, 0x1a8),
    selectedBase1b0: hexPtr(selectedBase),
    selectedBaseText1b0: bestEffortString(selectedBase),
    readBase1b8: readU64String(requestPtr, 0x1b8),
    locatorMeta1c0: readU64String(requestPtr, 0x1c0),
    locatorHandle1c8: hexPtr(locatorHandle),
    payloadBase1d0: readU64String(requestPtr, 0x1d0),
    payloadMode1d8: readU32(requestPtr, 0x1d8),
    codecKind1dc: readU32(requestPtr, 0x1dc),
    altBase1e0: readPointerString(requestPtr, 0x1e0),
    altHandle1e8: readPointerString(requestPtr, 0x1e8),
    altTail1f0Dec: readS64String(requestPtr, 0x1f0),
    altTail1f0Hex: readPointerString(requestPtr, 0x1f0),
    readBackend110: readPointerString(requestPtr, 0x110),
    decodeEntry118: readPointerString(requestPtr, 0x118),
    ioMode120: readU32(requestPtr, 0x120),
    ioInterface128: readPointerString(requestPtr, 0x128),
    hasLocator13c: readU8(requestPtr, 0x13c),
    flag13e: readU8(requestPtr, 0x13e),
    flag13f: readU8(requestPtr, 0x13f),
    flag140: readU8(requestPtr, 0x140),
    flag141: readU8(requestPtr, 0x141),
  };
}

function snapshotPayloadState(statePtr) {
  if (statePtr.isNull()) {
    return null;
  }
  return {
    ptr: hexPtr(statePtr),
    decoder10: readPointerString(statePtr, 0x10),
    crcExpected28: readU64String(statePtr, 0x28),
    readBase30: readU64String(statePtr, 0x30),
    bound40Dec: readS64String(statePtr, 0x40),
    bound40Hex: readPointerString(statePtr, 0x40),
    readOffset50Dec: readS64String(statePtr, 0x50),
    readOffset50Hex: readPointerString(statePtr, 0x50),
    readSize58: readU32(statePtr, 0x58),
    bufferSize70: readU32(statePtr, 0x70),
    buffer78: readPointerString(statePtr, 0x78),
    buffer80: readPointerString(statePtr, 0x80),
    flag89: readU8(statePtr, 0x89),
    flag8a: readU8(statePtr, 0x8a),
    payloadMode8c: readU8(statePtr, 0x8c),
    decodeFlag8d: readU8(statePtr, 0x8d),
    decryptCallbackA8: readPointerString(statePtr, 0xa8),
    decryptContextB0: readPointerString(statePtr, 0xb0),
  };
}

function findDivaModule() {
  const lowerName = DIVA_MODULE_NAME.toLowerCase();
  for (const module of Process.enumerateModules()) {
    const name = (module.name || '').toLowerCase();
    const path = (module.path || '').toLowerCase();
    if (name === lowerName || path.endsWith(lowerName)) {
      return module;
    }
  }
  return null;
}

function hookInternalFunction(module, rva, name, callbacks) {
  const address = module.base.add(rva);
  try {
    Interceptor.attach(address, callbacks);
    sendEvent({
      type: 'InternalHook',
      name,
      address: hexPtr(address),
      ok: true,
    });
  } catch (error) {
    sendEvent({
      type: 'InternalHook',
      name,
      address: hexPtr(address),
      ok: false,
      error: String(error),
    });
  }
}

function hookCreateFileW() {
  const address = Module.getExportByName('kernel32.dll', 'CreateFileW');
  Interceptor.attach(address, {
    onEnter(args) {
      this.path = readUtf16(args[0]);
    },
    onLeave(retval) {
      if (!this.path || !this.path.toLowerCase().endsWith('.cpk')) {
        return;
      }
      const handle = ptrKey(retval);
      cpkHandles.set(handle, this.path);
      sendEvent({
        type: 'CreateFileW',
        path: this.path,
        handle,
      });
    },
  });
}

function hookCloseHandle() {
  const address = Module.getExportByName('kernel32.dll', 'CloseHandle');
  Interceptor.attach(address, {
    onEnter(args) {
      this.handle = ptrKey(args[0]);
    },
    onLeave(_retval) {
      if (!cpkHandles.has(this.handle)) {
        return;
      }
      const path = cpkHandles.get(this.handle);
      cpkHandles.delete(this.handle);
      sendEvent({
        type: 'CloseHandle',
        path,
        handle: this.handle,
      });
    },
  });
}

function hookReadFile() {
  const address = Module.getExportByName('kernel32.dll', 'ReadFile');
  Interceptor.attach(address, {
    onEnter(args) {
      this.handle = ptrKey(args[0]);
      this.buffer = args[1];
      this.requested = args[2].toUInt32();
      this.readPtr = args[3];
      this.path = cpkHandles.get(this.handle) || null;
    },
    onLeave(retval) {
      if (retval.isNull() || !this.path) {
        return;
      }
      let actual = this.requested;
      if (!this.readPtr.isNull()) {
        try {
          actual = this.readPtr.readU32();
        } catch (_error) {
        }
      }
      sendEvent({
        type: 'ReadFile',
        path: this.path,
        handle: this.handle,
        requested: this.requested,
        actual,
        preview: readBytesHex(this.buffer, actual),
      });
    },
  });
}

function hookCryptImportKey() {
  const address = Module.getExportByName('advapi32.dll', 'CryptImportKey');
  Interceptor.attach(address, {
    onEnter(args) {
      this.data = args[1];
      this.length = args[2].toUInt32();
    },
    onLeave(retval) {
      sendEvent({
        type: 'CryptImportKey',
        ok: !retval.isNull(),
        length: this.length,
        preview: readBytesHex(this.data, this.length),
      });
    },
  });
}

function hookCryptDecrypt() {
  const address = Module.getExportByName('advapi32.dll', 'CryptDecrypt');
  Interceptor.attach(address, {
    onEnter(args) {
      this.final = !args[4].isNull() && args[4].toInt32() !== 0;
      this.buffer = args[5];
      this.lengthPtr = args[6];
      this.beforeLength = 0;
      if (!this.lengthPtr.isNull()) {
        try {
          this.beforeLength = this.lengthPtr.readU32();
        } catch (_error) {
        }
      }
    },
    onLeave(retval) {
      let afterLength = this.beforeLength;
      if (!this.lengthPtr.isNull()) {
        try {
          afterLength = this.lengthPtr.readU32();
        } catch (_error) {
        }
      }
      sendEvent({
        type: 'CryptDecrypt',
        ok: !retval.isNull(),
        final: this.final,
        beforeLength: this.beforeLength,
        afterLength,
        preview: readBytesHex(this.buffer, afterLength),
      });
    },
  });
}

function hookSteamApiInit() {
  const address = Module.getExportByName('steam_api64.dll', 'SteamAPI_Init');
  Interceptor.attach(address, {
    onLeave(retval) {
      sendEvent({
        type: 'SteamAPI_Init',
        ok: retval.toInt32() !== 0,
      });
    },
  });
}

function hookInternalRequestFlow(retriesLeft = 40) {
  const module = findDivaModule();
  if (module === null) {
    if (retriesLeft > 0) {
      setTimeout(() => hookInternalRequestFlow(retriesLeft - 1), 500);
      return;
    }
    sendEvent({
      type: 'InternalHook',
      name: 'module-lookup',
      ok: false,
      error: `${DIVA_MODULE_NAME} not found`,
    });
    return;
  }

  sendEvent({
    type: 'InternalHook',
    name: 'module-lookup',
    ok: true,
    module: module.name,
    base: hexPtr(module.base),
    path: module.path || null,
  });

  hookInternalFunction(module, INTERNAL_RVAS.resolveRequest, 'resolve-request', {
    onEnter(args) {
      this.objectPtr = args[0];
      this.pathPtr = args[1];
      this.outPtr = args[2];
      this.statusPtr = args[3];
    },
    onLeave(retval) {
      sendEvent({
        type: 'ResolveRequest',
        retval: retval.toInt32(),
        objectPtr: hexPtr(this.objectPtr),
        pathPtr: hexPtr(this.pathPtr),
        pathText: bestEffortString(this.pathPtr),
        outPtr: hexPtr(this.outPtr),
        statusPtr: hexPtr(this.statusPtr),
        statusValue: this.statusPtr.isNull() ? null : readU32(this.statusPtr, 0),
        result: snapshotResolveResult(this.outPtr),
      });
    },
  });

  hookInternalFunction(module, INTERNAL_RVAS.requestSetup, 'request-setup', {
    onEnter(args) {
      this.requestPtr = args[0];
      this.rawInput = args[1];
      this.pathPtr = args[2];
      this.arg = args[3].toInt32();
    },
    onLeave(retval) {
      sendEvent({
        type: 'RequestSetup',
        retval: retval.toInt32(),
        requestPtr: hexPtr(this.requestPtr),
        rawInputPtr: hexPtr(this.rawInput),
        rawInputText: bestEffortString(this.rawInput),
        pathPtr: hexPtr(this.pathPtr),
        pathText: bestEffortString(this.pathPtr),
        arg: this.arg,
        request: snapshotRequest(this.requestPtr),
      });
    },
  });

  hookInternalFunction(module, INTERNAL_RVAS.requestBound, 'request-bound', {
    onEnter(args) {
      this.requestPtr = args[0];
      this.outPtr = args[1];
    },
    onLeave(retval) {
      let resolvedBound = null;
      if (!this.outPtr.isNull()) {
        try {
          resolvedBound = this.outPtr.readS64().toString();
        } catch (_error) {
        }
      }
      sendEvent({
        type: 'RequestBound',
        retval: retval.toInt32(),
        requestPtr: hexPtr(this.requestPtr),
        outPtr: hexPtr(this.outPtr),
        resolvedBound,
        request: snapshotRequest(this.requestPtr),
      });
    },
  });

  hookInternalFunction(module, INTERNAL_RVAS.decoderResolve, 'decoder-resolve', {
    onEnter(args) {
      this.index = args[0].toUInt32();
      this.codecKind = args[1].toUInt32();
    },
    onLeave(retval) {
      let table = 'default';
      if (this.codecKind === 0x80) {
        table = 'special-0x80';
      } else if (this.codecKind === 0x81) {
        table = 'special-0x81';
      }
      sendEvent({
        type: 'DecoderResolve',
        index: this.index,
        codecKind: this.codecKind,
        selectedTable: table,
        decoderPtr: hexPtr(retval),
      });
    },
  });

  hookInternalFunction(module, INTERNAL_RVAS.payloadSetup, 'payload-setup', {
    onEnter(args) {
      this.statePtr = args[0];
    },
    onLeave(retval) {
      sendEvent({
        type: 'PayloadSetup',
        retval: retval.toInt32(),
        statePtr: hexPtr(this.statePtr),
        payloadState: snapshotPayloadState(this.statePtr),
      });
    },
  });
}

function main() {
  hookCreateFileW();
  hookCloseHandle();
  hookReadFile();
  hookCryptImportKey();
  hookCryptDecrypt();
  hookSteamApiInit();
  hookInternalRequestFlow();
  sendEvent({ type: 'agent-ready' });
}

setImmediate(main);
