// Tests de latence (ouverts depuis Calibration). Port série à 115200 bauds.
//
// --- Test de latence caméra : commandes d'un octet --------------------------------
//   'P'  ping      -> répond 'P' immédiatement (mesure de l'aller-retour série)
//   'L'  LED on    -> allume la LED 13 tout de suite, puis répond 'L'
//   'O'  LED off   -> éteint la LED 13, puis répond 'O'
// La LED est allumée AVANT la réponse : la réponse ne retarde pas l'allumage.
//
// --- Test de latence de bout en bout : un essai entier piloté par l'Arduino ----------
//   'E' ou 'S' suivi de "<délai_min_ms> <délai_max_ms> <durée_led_ms> <seuil_mV>\n"
//     E = front seulement : instant du premier front montant sur A0
//     S = signal : en plus, enregistre A0 pendant toute la durée d'allumage
//   L'Arduino répond "A\n", attend un délai aléatoire (entre min et max), allume la LED et
//   envoie "!\n" aussitôt, mesure A0 pendant la durée d'allumage, éteint la LED, puis envoie :
//     "R <E|S> <t_led_us> <t_front_us ou -1> <t_fin_us> <n> <période_us>\n"
//     "D <n échantillons en hexadécimal, 2 caractères chacun>\n"     (mode S seulement)
//   Tous les instants sont des micros() de l'Arduino : seules leurs différences comptent.
//   Échantillon i (0..n-1) : pris à t_led + i * période (± une lecture, ~30 µs), valeur 0-255
//   pour 0-5 V. Le front est cherché sur CHAQUE lecture (~30 µs), pas seulement sur les
//   échantillons gardés : sa précision ne dépend pas du mode.
//   Un front = A0 passe au-dessus du seuil après avoir été en dessous (seuil - HYSTERESIS_MV)
//   depuis l'allumage. Si A0 est déjà haut à l'allumage, il doit d'abord redescendre.
//   'X' pendant un essai : abandon, LED éteinte, réponse "X\n".
//
// Mémoire : un Uno n'a que 2 Ko de RAM, d'où MAX_SAMPLES échantillons de 8 bits par essai.
// La période d'échantillonnage s'adapte : max(MIN_PERIOD_US, durée / MAX_SAMPLES).

const int LED_PIN = 13;
const int SIGNAL_PIN = A0;
const int MAX_SAMPLES = 1200;
const unsigned long MIN_PERIOD_US = 100;
const long HYSTERESIS_MV = 200;

uint8_t samples[MAX_SAMPLES];

void runTrial(bool record);

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  // Horloge de l'ADC à 500 kHz (prédiviseur 32) : une lecture ~30 µs au lieu de ~112 µs
  ADCSRA = (ADCSRA & ~0x07) | 0x05;
  randomSeed(analogRead(A1) ^ micros());
  Serial.begin(115200);
  Serial.setTimeout(200);
}

void loop() {
  if (Serial.available() > 0) {
    char command = Serial.read();
    if (command == 'P') {
      Serial.write('P');
    } else if (command == 'L') {
      digitalWrite(LED_PIN, HIGH);
      Serial.write('L');
    } else if (command == 'O') {
      digitalWrite(LED_PIN, LOW);
      Serial.write('O');
    } else if (command == 'E' || command == 'S') {
      runTrial(command == 'S');
    }
  }
}

// Vrai si le PC a demandé l'abandon ('X')
bool abortRequested() {
  return Serial.available() > 0 && Serial.peek() == 'X' && Serial.read() == 'X';
}

void runTrial(bool record) {
  long minMs = Serial.parseInt();
  long maxMs = Serial.parseInt();
  long ledMs = Serial.parseInt();
  long thresholdMv = Serial.parseInt();
  while (Serial.available() > 0 && Serial.peek() != 'X') Serial.read();   // fin de ligne
  if (minMs < 0 || maxMs < minMs || ledMs <= 0 || ledMs > 60000 || thresholdMv <= 0 || thresholdMv > 5000) {
    Serial.println("ERR parameters");
    return;
  }
  Serial.println("A");

  // 1. Délai aléatoire, décidé ici : le PC ne sait pas quand la LED va s'allumer
  unsigned long waitUs = (unsigned long)random(minMs, maxMs + 1) * 1000UL;
  unsigned long start = micros();
  while (micros() - start < waitUs) {
    if (abortRequested()) { Serial.println("X"); return; }
  }

  int high = (int)(thresholdMv * 1023L / 5000L);
  int low = (int)(max(0L, thresholdMv - HYSTERESIS_MV) * 1023L / 5000L);
  unsigned long durationUs = (unsigned long)ledMs * 1000UL;
  unsigned long period = record ? max(MIN_PERIOD_US, durationUs / MAX_SAMPLES) : 0;

  // 2. Allumage, signalé tout de suite au PC
  digitalWrite(LED_PIN, HIGH);
  unsigned long tLed = micros();
  Serial.println("!");

  // 3. Mesure de A0 pendant toute la durée d'allumage
  bool armed = false, edgeFound = false, aborted = false;
  unsigned long tEdge = 0, nextSample = tLed;
  int n = 0;
  while (micros() - tLed < durationUs) {
    if (abortRequested()) { aborted = true; break; }
    int value = analogRead(SIGNAL_PIN);
    unsigned long t = micros();
    if (!edgeFound) {
      if (value < low) armed = true;
      else if (armed && value >= high) { edgeFound = true; tEdge = t; }
    }
    if (record && n < MAX_SAMPLES && (long)(t - nextSample) >= 0) {
      samples[n++] = value >> 2;
      nextSample += period;
    }
  }
  digitalWrite(LED_PIN, LOW);
  unsigned long tEnd = micros();
  if (aborted) { Serial.println("X"); return; }

  // 4. Résultats
  Serial.print("R ");
  Serial.print(record ? 'S' : 'E');
  Serial.print(' '); Serial.print(tLed);
  Serial.print(' '); if (edgeFound) Serial.print(tEdge); else Serial.print(-1);
  Serial.print(' '); Serial.print(tEnd);
  Serial.print(' '); Serial.print(n);
  Serial.print(' '); Serial.println(period);
  if (record) {
    const char hex[] = "0123456789ABCDEF";
    Serial.print("D ");
    for (int i = 0; i < n; i++) {
      Serial.write(hex[samples[i] >> 4]);
      Serial.write(hex[samples[i] & 0x0F]);
    }
    Serial.println();
  }
}
