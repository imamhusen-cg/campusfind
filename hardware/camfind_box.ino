/*
 * camfind_box.ino - Reliable 2-Way Arduino Uno sketch for CamFind Drop Box
 *
 * Components Used (Minimal 4-Part Setup):
 *   1. Arduino Uno
 *   2. I2C 16x2 LCD Display (GND->GND, VCC->5V, SDA->A4, SCL->A5)
 *   3. 4x4 Matrix Keypad (Rows->6,5,4,3 | Cols->2,A0,A1,A2)
 *   4. Breadboard (shared +5V and -GND rails)
 *
 * Keypad Controls:
 *   A -> LOST Mode   (Item 1-5 -> Zone 1-5 -> Roll 0-9 -> #)
 *   B -> FOUND Mode  (Item 1-5 -> Zone 1-5 -> #)
 *   C -> PICKUP Mode (4-Digit Pickup Code -> #)
 *   * -> Back / Delete 1 digit
 *   D -> Cancel / Reset to Home screen
 */

#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Keypad.h>

LiquidCrystal_I2C *lcd = nullptr;

const byte ROWS = 4;
const byte COLS = 4;
char keys[ROWS][COLS] = {
  {'1', '2', '3', 'A'},
  {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'},
  {'*', '0', '#', 'D'}
};

byte rowPins[ROWS] = {A2, A1, A0, 2};
byte colPins[COLS] = {3, 4, 5, 6};
Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

String mode = "";        // "LOST", "FOUND", or "COLLECT"
int step = 0;            // 1=Item, 2=Zone, 3=Roll (LOST only)
String itemCode = "";
String zoneCode = "";
String inputBuf = "";

uint8_t detectI2cLcdAddress() {
  Wire.begin();
  Wire.setWireTimeout(25000, true);
  Wire.setClock(100000);
  uint8_t preferred[2] = {0x27, 0x3F};
  for (int i = 0; i < 2; i++) {
    Wire.beginTransmission(preferred[i]);
    if (Wire.endTransmission() == 0) return preferred[i];
  }
  for (uint8_t addr = 0x20; addr <= 0x3F; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) return addr;
  }
  return 0;
}

String zoneLabel(String code) {
  if (code == "1") return "1:Library";
  if (code == "2") return "2:Canteen";
  if (code == "3") return "3:Main Blk";
  if (code == "4") return "4:Lab";
  if (code == "5") return "5:Classroom";
  return code;
}

void showNotice(String line1, String line2, unsigned long waitMs) {
  if (!lcd) return;
  lcd->clear();
  lcd->setCursor(0, 0);
  lcd->print(line1);
  lcd->setCursor(0, 1);
  lcd->print(line2);
  delay(waitMs);
}

void showWelcome() {
  mode = "";
  step = 0;
  itemCode = "";
  zoneCode = "";
  inputBuf = "";
  if (!lcd) return;
  lcd->clear();
  lcd->setCursor(0, 0);
  lcd->print("A=LOST   B=FOUND");
  lcd->setCursor(0, 1);
  lcd->print("C=PICKUP CODE");
}

void showStepPrompt() {
  if (!lcd) return;
  lcd->clear();
  if (mode == "COLLECT") {
    lcd->setCursor(0, 0);
    lcd->print("PICKUP CODE + #");
    lcd->setCursor(0, 1);
    lcd->print("Code: " + inputBuf);
    return;
  }

  if (step == 1) {
    lcd->setCursor(0, 0);
    lcd->print(mode + ": Item 1-5");
    lcd->setCursor(0, 1);
    lcd->print("1Pn 2Tc 3Bt 4ID 5Ot");
  } else if (step == 2) {
    lcd->setCursor(0, 0);
    if (mode == "FOUND" && zoneCode.length() > 0) {
      lcd->print("Zone:" + zoneLabel(zoneCode));
      lcd->setCursor(0, 1);
      lcd->print("#=Send | *=Back");
    } else {
      lcd->print("Zone? 1Lb 2Cn");
      lcd->setCursor(0, 1);
      lcd->print("3Mn 4Lab 5Cls");
    }
  } else if (step == 3) {
    lcd->setCursor(0, 0);
    lcd->print("Roll Digits + #");
    lcd->setCursor(0, 1);
    lcd->print("Roll: " + inputBuf);
  }
}

String readSerialReply(unsigned long timeoutMs) {
  unsigned long start = millis();
  String reply = "";
  while (millis() - start < timeoutMs) {
    if (Serial.available() > 0) {
      reply = Serial.readStringUntil('\n');
      reply.trim();
      if (reply.length() > 0) break;
    }
  }
  return reply;
}

void handleDropResponse() {
  if (lcd) {
    lcd->clear();
    lcd->setCursor(0, 0);
    lcd->print("Syncing Portal..");
  }
  String reply = readSerialReply(4500);

  if (reply.startsWith("MATCH|")) {
    String detail = reply.substring(6);
    if (detail.length() > 16) detail = detail.substring(0, 16);
    showNotice("MATCH FOUND!", detail, 4500);
  } else if (reply.startsWith("OK|")) {
    String ref = reply.substring(3);
    if (ref.length() > 16) ref = ref.substring(0, 16);
    showNotice(mode + " PUBLISHED!", ref, 2800);
  } else {
    showNotice("PORTAL OFFLINE?", "Check USB Bridge", 2500);
  }
  showWelcome();
}

void handleVerifyResponse() {
  if (lcd) {
    lcd->clear();
    lcd->setCursor(0, 0);
    lcd->print("Checking code...");
  }
  String reply = readSerialReply(4500);

  if (reply.startsWith("OK|")) {
    String itemName = reply.substring(3);
    if (itemName.length() > 16) itemName = itemName.substring(0, 16);
    showNotice("VALID! TAKE ITEM", itemName, 4000);
  } else {
    showNotice("INVALID CODE!", "Press C to retry", 3000);
  }
  showWelcome();
}

void setup() {
  Serial.begin(9600);
  delay(200);
  keypad.setDebounceTime(25);
  keypad.setHoldTime(200);

  uint8_t addr = detectI2cLcdAddress();
  if (addr != 0) {
    Serial.print("INFO|I2C_LCD_FOUND=0x");
    Serial.println(addr, HEX);
    lcd = new LiquidCrystal_I2C(addr, 16, 2);
  } else {
    Serial.println("INFO|I2C_LCD_NOT_FOUND");
    lcd = new LiquidCrystal_I2C(0x27, 16, 2);
  }
  lcd->init();
  lcd->backlight();
  showWelcome();
}

void loop() {
  char key = keypad.getKey();
  if (!key) return;

  Serial.print("KEY|");
  Serial.println(key);

  if (key == 'D') {
    showNotice("Cancelled!", "Returning Home..", 600);
    showWelcome();
    return;
  }

  if (key == 'A') {
    mode = "LOST";
    step = 1;
    itemCode = "";
    zoneCode = "";
    inputBuf = "";
    showStepPrompt();
    return;
  }

  if (key == 'B') {
    mode = "FOUND";
    step = 1;
    itemCode = "";
    zoneCode = "";
    inputBuf = "";
    showStepPrompt();
    return;
  }

  if (key == 'C') {
    mode = "COLLECT";
    step = 0;
    inputBuf = "";
    showStepPrompt();
    return;
  }

  if (mode == "") {
    showNotice("Press A=LOST", "B=FOUND C=PICKUP", 1100);
    showWelcome();
    return;
  }

  if (key == '*') {
    if (mode == "COLLECT") {
      if (inputBuf.length() > 0) inputBuf.remove(inputBuf.length() - 1);
      else { showWelcome(); return; }
    } else if (step == 3 && inputBuf.length() > 0) {
      inputBuf.remove(inputBuf.length() - 1);
    } else if (step == 2 && mode == "FOUND" && zoneCode.length() > 0) {
      zoneCode = "";
    } else if (step > 1) {
      step--;
      if (step == 1) itemCode = "";
      if (step == 2) zoneCode = "";
    } else {
      showWelcome();
      return;
    }
    showStepPrompt();
    return;
  }

  if (key == '#') {
    if (mode == "COLLECT") {
      if (inputBuf.length() != 4) {
        showNotice("Enter 4 digits!", "Try again...", 1000);
        showStepPrompt();
        return;
      }
      Serial.println("VERIFY|" + inputBuf);
      handleVerifyResponse();
      return;
    }

    if (mode == "FOUND" && step == 2 && zoneCode.length() > 0) {
      Serial.println("DROP|FOUND|" + itemCode + "|" + zoneCode);
      handleDropResponse();
      return;
    }

    if (mode == "LOST" && step == 3) {
      if (inputBuf.length() < 3) {
        showNotice("Need 3+ digits!", "Enter Roll No.", 1000);
        showStepPrompt();
        return;
      }
      Serial.println("DROP|LOST|" + itemCode + "|" + zoneCode + "|" + inputBuf);
      handleDropResponse();
      return;
    }

    showNotice("Pick 1-5 first!", "Then press #", 900);
    showStepPrompt();
    return;
  }

  if (mode == "COLLECT") {
    if (inputBuf.length() < 4 && key >= '0' && key <= '9') {
      inputBuf += key;
      showStepPrompt();
    } else {
      showNotice("Digits 0-9 only!", "4 digits + #", 800);
      showStepPrompt();
    }
    return;
  }

  if (step == 1) {
    if (key >= '1' && key <= '5') {
      itemCode = String(key);
      step = 2;
      showStepPrompt();
    } else {
      showNotice("Use keys 1 to 5!", "Choose Item", 800);
      showStepPrompt();
    }
    return;
  }

  if (step == 2) {
    if (key >= '1' && key <= '5') {
      zoneCode = String(key);
      if (mode == "LOST") {
        step = 3;
        inputBuf = "";
      }
      showStepPrompt();
    } else {
      showNotice("Use keys 1 to 5!", "Choose Zone", 800);
      showStepPrompt();
    }
    return;
  }

  if (mode == "LOST" && step == 3) {
    if (inputBuf.length() < 8 && key >= '0' && key <= '9') {
      inputBuf += key;
      showStepPrompt();
    } else if (key < '0' || key > '9') {
      showNotice("Digits 0-9 only!", "Enter Roll No.", 800);
      showStepPrompt();
    }
  }
}
