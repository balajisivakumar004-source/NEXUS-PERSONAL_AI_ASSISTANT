class ActionResult {
  final String actionId;
  final String actionType;
  final String status;
  final String message;
  final int timestamp;

  ActionResult({
    required this.actionId,
    required this.actionType,
    required this.status,
    required this.message,
    required this.timestamp,
  });

  factory ActionResult.fromJson(Map<String, dynamic> json) {
    return ActionResult(
      actionId: json['action_id'] ?? '',
      actionType: json['action_type'] ?? '',
      status: json['status'] ?? 'SUCCESS',
      message: json['message'] ?? '',
      timestamp: json['timestamp'] ?? DateTime.now().millisecondsSinceEpoch,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'action_id': actionId,
      'action_type': actionType,
      'status': status,
      'message': message,
      'timestamp': timestamp,
    };
  }
}
