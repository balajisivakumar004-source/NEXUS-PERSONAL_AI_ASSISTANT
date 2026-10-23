import 'dart:io';
import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';

class OCRResult {
  final bool success;
  final String text;
  final String? errorMessage;
  final bool hasText;

  OCRResult({
    required this.success,
    required this.text,
    this.errorMessage,
    required this.hasText,
  });
}

class OCRService {
  TextRecognizer? _textRecognizer;

  TextRecognizer _getRecognizer() {
    return _textRecognizer ??= TextRecognizer(script: TextRecognitionScript.latin);
  }

  /// Process an image file and return recognized text
  Future<OCRResult> processImageFile(File imageFile) async {
    return processImagePath(imageFile.path);
  }

  /// Process an image file by path and return recognized text
  Future<OCRResult> processImagePath(String imagePath) async {
    try {
      final file = File(imagePath);
      if (!await file.exists()) {
        return OCRResult(
          success: false,
          text: '',
          hasText: false,
          errorMessage: 'Image file does not exist.',
        );
      }

      final inputImage = InputImage.fromFilePath(imagePath);
      final recognizer = _getRecognizer();
      final RecognizedText recognizedText = await recognizer.processImage(inputImage);

      final cleanText = recognizedText.text.trim();
      if (cleanText.isEmpty) {
        return OCRResult(
          success: true,
          text: '',
          hasText: false,
          errorMessage: null,
        );
      }

      return OCRResult(
        success: true,
        text: cleanText,
        hasText: true,
        errorMessage: null,
      );
    } catch (e) {
      return OCRResult(
        success: false,
        text: '',
        hasText: false,
        errorMessage: e.toString(),
      );
    }
  }

  /// Close and release the recognizer resources
  Future<void> dispose() async {
    try {
      await _textRecognizer?.close();
    } catch (_) {}
    _textRecognizer = null;
  }
}
