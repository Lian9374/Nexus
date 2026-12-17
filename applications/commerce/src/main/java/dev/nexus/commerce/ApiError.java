package dev.nexus.commerce;

import java.util.Map;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.ServletRequestBindingException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.http.converter.HttpMessageNotReadableException;

final class ApiError extends RuntimeException {
    final int status;
    final String code;
    ApiError(int status, String code) { super(code); this.status=status; this.code=code; }
    static ApiError denied() { return new ApiError(403,"ACCESS_DENIED"); }
    static ApiError bad(String code) { return new ApiError(422,code); }
    static ApiError missing(String code) { return new ApiError(404,code); }
    static ApiError conflict(String code) { return new ApiError(409,code); }
}

@RestControllerAdvice
class ApiErrors {
    @ExceptionHandler(ApiError.class)
    ResponseEntity<Map<String,Object>> handled(ApiError error) {
        return ResponseEntity.status(error.status).body(Map.of(
            "code",error.code,"message",error.code,"retryable",false,
            "needs_human",error.code.startsWith("APPROVAL_"),
            "authorization_failure",error.status==401 || error.status==403,
            "request_id",UUID.randomUUID().toString()));
    }

    @ExceptionHandler({MethodArgumentNotValidException.class,HttpMessageNotReadableException.class,
        ServletRequestBindingException.class,MethodArgumentTypeMismatchException.class})
    ResponseEntity<Map<String,Object>> malformed(Exception failure) {
        return handled(new ApiError(400,"INVALID_REQUEST"));
    }

    @ExceptionHandler(DataIntegrityViolationException.class)
    ResponseEntity<Map<String,Object>> integrity(DataIntegrityViolationException failure) {
        return handled(ApiError.conflict("STATE_CONFLICT"));
    }
}
