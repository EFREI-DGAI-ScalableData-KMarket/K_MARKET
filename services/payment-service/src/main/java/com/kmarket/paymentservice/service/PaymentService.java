package com.kmarket.paymentservice.service;

import com.kmarket.paymentservice.domain.PaymentStatus;
import com.kmarket.paymentservice.dto.PaymentCreateRequest;
import com.kmarket.paymentservice.dto.PaymentResponse;
import com.kmarket.paymentservice.entity.Payment;
import com.kmarket.paymentservice.exception.ApiException;
import com.kmarket.paymentservice.exception.PaymentDeclinedException;
import com.kmarket.paymentservice.repository.PaymentRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Lazy;
import org.springframework.transaction.annotation.Propagation;

@Service
@RequiredArgsConstructor
public class PaymentService {
    private static final String REASON_AMOUNT_OVER_LIMIT = "amount_over_limit";

    private final PaymentRepository paymentRepository;

    // Passer par le proxy Spring, sinon le REQUIRES_NEW de persistFailed est ignoré.
    @Autowired
    @Lazy
    private PaymentService self;

    @Value("${payments.limit-cents:20000}")
    private int limitCents;

    @Transactional
    public PaymentResponse capture(String idempotencyKey, PaymentCreateRequest request) {
        var existing = paymentRepository.findByIdempotencyKey(idempotencyKey);
        if (existing.isPresent()) {
            return replayOrConflict(existing.get(), request);
        }

        if (request.amountCents() > limitCents) {
            // Le refus est enregistré : une relance avec la même clé rejoue le même 422.
            self.persistFailed(idempotencyKey, request);
            throw new PaymentDeclinedException(
                    "Amount " + request.amountCents() + " cents exceeds the limit", request.amountCents(), limitCents);
        }

        Payment payment = new Payment();
        payment.setOrderId(request.orderId());
        payment.setIdempotencyKey(idempotencyKey);
        payment.setAmountCents(request.amountCents());
        payment.setStatus(PaymentStatus.SUCCEEDED.value());
        payment.setFailureReason(null);

        try {
            paymentRepository.saveAndFlush(payment);
        } catch (DataIntegrityViolationException ex) {
            // Même clé en parallèle : la contrainte UNIQUE ne laisse passer qu'un seul débit.
            throw ApiException.conflict("A payment already exists for this Idempotency-Key");
        }
        return PaymentResponse.from(payment);
    }

    @Transactional(readOnly = true)
    public PaymentResponse getByOrderId(int orderId) {
        return paymentRepository.findFirstByOrderIdOrderByIdDesc(orderId)
                .map(PaymentResponse::from)
                .orElseThrow(() -> ApiException.notFound("No payment found for order " + orderId));
    }

    @Transactional
    public PaymentResponse refund(int orderId) {
        Payment payment = paymentRepository.findFirstByOrderIdOrderByIdDesc(orderId)
                .orElseThrow(() -> ApiException.notFound("No payment found for order " + orderId));

        String status = payment.getStatus();
        if (PaymentStatus.REFUNDED.value().equals(status)) {
            throw ApiException.conflict("Payment for order " + orderId + " is already refunded");
        }
        if (!PaymentStatus.SUCCEEDED.value().equals(status)) {
            throw ApiException.conflict(
                    "Payment for order " + orderId + " cannot be refunded (status " + status + ")");
        }

        payment.setStatus(PaymentStatus.REFUNDED.value());
        payment.setFailureReason(null);
        paymentRepository.saveAndFlush(payment);
        return PaymentResponse.from(payment);
    }

    private PaymentResponse replayOrConflict(Payment existing, PaymentCreateRequest request) {
        boolean sameRequest = existing.getOrderId().equals(request.orderId())
                && existing.getAmountCents().equals(request.amountCents());
        if (!sameRequest) {
            throw ApiException.conflict("Idempotency-Key already used with a different request payload");
        }
        if (PaymentStatus.FAILED.value().equals(existing.getStatus())) {
            throw new PaymentDeclinedException(
                    "Amount " + existing.getAmountCents() + " cents exceeds the limit",
                    existing.getAmountCents(), limitCents);
        }
        return PaymentResponse.from(existing);
    }

    // Transaction à part : la ligne 'failed' reste en base même si capture() lève une exception.
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void persistFailed(String idempotencyKey, PaymentCreateRequest request) {
        Payment payment = new Payment();
        payment.setOrderId(request.orderId());
        payment.setIdempotencyKey(idempotencyKey);
        payment.setAmountCents(request.amountCents());
        payment.setStatus(PaymentStatus.FAILED.value());
        payment.setFailureReason(REASON_AMOUNT_OVER_LIMIT);
        try {
            paymentRepository.saveAndFlush(payment);
        } catch (DataIntegrityViolationException ex) {
            // un autre thread a déjà enregistré ce refus
        }
    }
}
