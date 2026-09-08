enum PhoneTaskStatus {
  queued,
  running,
  completed,
  failed,
  cancelled,
}

class PhoneTask {
  final String id;
  final String action; // OPEN_APP, SEND_WHATSAPP_MESSAGE, CALL_CONTACT, OPEN_CHAT
  final String target; // whatsapp, gallery, instagram, Balaji, etc.
  final Map<String, dynamic> parameters;
  PhoneTaskStatus status;
  final DateTime createdAt;
  String? result;
  String? error;

  PhoneTask({
    required this.id,
    required this.action,
    required this.target,
    this.parameters = const {},
    this.status = PhoneTaskStatus.queued,
    DateTime? createdAt,
    this.result,
    this.error,
  }) : createdAt = createdAt ?? DateTime.now();

  Map<String, dynamic> toJson() => {
        'id': id,
        'action': action,
        'target': target,
        'parameters': parameters,
        'status': status.name,
        'createdAt': createdAt.toIso8601String(),
        'result': result,
        'error': error,
      };
}
