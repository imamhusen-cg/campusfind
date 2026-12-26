/*
 * camfind_box.ino - 2-Way Arduino Uno sketch for CamFind Drop Box
 *
 * Wiring (unchanged):
 * - 16x2 LCD: RS=12, E=11, D4=10, D5=9, D6=8, D7=7 (+ 10kOhm Pot on V0)
 * - 4x4 Keypad: Rows = 6, 5, 4, 3 | Cols = 2, A0, A1, A2
 * - Buttons: Red LOST = A3, Green FOUND = A4 (internal INPUT_PULLUP)
 * - LEDs (with 220Ohm resistors): Red = A5, Green = 13
 *
 * Modes:
 * 1. Green FOUND button -> Press 1-5 + # -> Auto-publishes item to Browse Items!
 *    (1=Pen/Stationery, 2=Electronics, 3=Bottle, 4=ID/Keys, 5=Other)
 * 2. Red LOST button    -> Press 1-5 + # -> Auto-publishes Lost notice!
 * 3. Press 'C' on Keypad -> Enter 4-digit Pickup Code + # -> Verifies with website!
 *    (Green LED = VALID! TAKE ITEM | Red LED = INVALID CODE!)
 */

#include <LiquidCrystal.h>
#include <Keypad.h>

LiquidCrystal lcd(12, 11, 10, 9, 8, 7);

const byte ROWS = 4;
const byte COLS = 4;
char keys[ROWS][COLS] = {
  {'1', '2', '3', 'A'},
  {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'},
  {'*', '0', '#', 'D'}
};

byte rowPins[ROWS] = {6, 5, 4, 3};
byte colPins[COLS] = {2, A0, A1, A2};
Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

const int BTN_LOST  = A3;
const int BTN_FOUND = A4;
const int LED_RED   = A5;
const int LED_GREEN = 13;

String mode = "";        // "FOUND", "LOST", or "COLLECT"
String codeBuf = "";

void showWelcome() {
  mode = "";
  codeBuf = "";
  digitalWrite(LED_RED, LOW);
  digitalWrite(LED_GREEN, LOW);
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("CAMFIND DROP BOX");
  lcd.setCursor(0, 1);
  lcd.print("FND/LST | C=Pick");
}

void showDropPrompt() {
  lcd.clear();
  lcd.setCursor(0, 0);
  if (codeBuf.length() == 0) {
    lcd.print(mode + ": 1-5 + #");
    lcd.setCursor(0, 1);
    lcd.print("1Pen 2El 3Bt 4ID");
  } else {
    lcd.print(mode + " | *=Clr #=OK");
    lcd.setCursor(0, 1);
    lcd.print("Type Code: " + codeBuf);
  }
}

void showCollectPrompt() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("PICKUP CODE + #");
  lcd.setCursor(0, 1);
  lcd.print("Code: " + codeBuf);
}

void handleVerifyResponse() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Checking code...");

  unsigned long start = millis();
  String reply = "";
  while (millis() - start < 4000) {
    if (Serial.available() > 0) {
      reply = Serial.readStringUntil('\n');
      reply.trim();
      if (reply.length() > 0) break;
    }
  }

  lcd.clear();
  if (reply.startsWith("OK|")) {
    String itemName = reply.substring(3);
    if (itemName.length() > 16) itemName = itemName.substring(0, 16);
    digitalWrite(LED_GREEN, HIGH);
    digitalWrite(LED_RED, LOW);
    lcd.setCursor(0, 0);
    lcd.print("VALID! TAKE ITEM");
    lcd.setCursor(0, 1);
    lcd.print(itemName);
    delay(4000);
  } else {
    digitalWrite(LED_RED, HIGH);
    digitalWrite(LED_GREEN, LOW);
    lcd.setCursor(0, 0);
    lcd.print("INVALID CODE!");
    lcd.setCursor(0, 1);
    lcd.print("Check & try C");
    delay(3000);
  }
  showWelcome();
}

void setup() {
  Serial.begin(9600);
  pinMode(BTN_LOST, INPUT_PULLUP);
  pinMode(BTN_FOUND, INPUT_PULLUP);
  pinMode(LED_RED, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);

  lcd.begin(16, 2);
  showWelcome();
}

void loop() {
  if (digitalRead(BTN_LOST) == LOW) {
    mode = "LOST";
    codeBuf = "";
    digitalWrite(LED_RED, HIGH);
    digitalWrite(LED_GREEN, LOW);
    showDropPrompt();
    delay(250);
  }

  if (digitalRead(BTN_FOUND) == LOW) {
    mode = "FOUND";
    codeBuf = "";
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_GREEN, HIGH);
    showDropPrompt();
    delay(250);
  }

  char key = keypad.getKey();
  if (!key) return;

  // Press 'C' anytime to enter Pickup Code Verification mode
  if (key == 'C') {
    mode = "COLLECT";
    codeBuf = "";
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_GREEN, LOW);
    showCollectPrompt();
    return;
  }

  if (mode == "") {
    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("Press FOUND/LOST");
    lcd.setCursor(0, 1);
    lcd.print("or C for Pickup!");
    delay(1300);
    showWelcome();
    return;
  }

  if (key == '*') {
    if (codeBuf.length() > 0) {
      codeBuf.remove(codeBuf.length() - 1);
    }
    if (mode == "COLLECT") showCollectPrompt();
    else showDropPrompt();
    return;
  }

  if (key == '#') {
    if (mode == "COLLECT") {
      if (codeBuf.length() == 0) return;
      Serial.println("VERIFY|" + codeBuf);
      handleVerifyResponse();
      return;
    }

    if (codeBuf.length() == 0) codeBuf = "5";
    Serial.println("DROP|" + mode + "|" + codeBuf);
    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print(mode + " #" + codeBuf);
    lcd.setCursor(0, 1);
    lcd.print("PUBLISHED LIVE!");
    delay(2500);
    showWelcome();
    return;
  }

  if (codeBuf.length() < 6) {
    codeBuf += key;
    if (mode == "COLLECT") showCollectPrompt();
    else showDropPrompt();
  }
}
